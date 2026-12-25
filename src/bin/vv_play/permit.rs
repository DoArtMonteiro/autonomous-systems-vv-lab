use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::ffi::c_void;
use std::fs::{File, OpenOptions};
use std::io::{self, Read};
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::path::Path;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use super::{PROFILE, ROOT};
const DENIED: &str = "Autorização ausente, inválida ou expirada.";
const RESOURCE_ERROR: &str = "Sessão ocupada ou limites de recursos indisponíveis.";
const OPEN_REPARSE_POINT: u32 = 0x0020_0000;
const BACKUP_SEMANTICS: u32 = 0x0200_0000;
const DELETE_ON_CLOSE: u32 = 0x0400_0000;
const REPARSE_POINT: u32 = 0x400;
const SHARE_READ: u32 = 1;
const SHARE_DELETE: u32 = 4;

#[derive(Deserialize)]
struct Profile {
    id: String,
    exe: String,
    expires: u64,
}

#[derive(Deserialize)]
struct Token {
    profile: String,
    expires: u64,
}

fn unix_time() -> Result<u64, &'static str> {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .map_err(|_| DENIED)
}

fn ordinary(file: &File, directory: bool) -> Result<(), &'static str> {
    let meta = file.metadata().map_err(|_| DENIED)?;
    if meta.file_attributes() & REPARSE_POINT == 0
        && if directory {
            meta.is_dir()
        } else {
            meta.is_file()
        }
    {
        Ok(())
    } else {
        Err(DENIED)
    }
}

fn pin_directory(path: &Path) -> Result<File, &'static str> {
    let file = OpenOptions::new()
        .read(true)
        .share_mode(SHARE_READ)
        .custom_flags(OPEN_REPARSE_POINT | BACKUP_SEMANTICS)
        .open(path)
        .map_err(|_| DENIED)?;
    ordinary(&file, true)?;
    Ok(file)
}

fn contents(file: File, max: usize) -> Result<Vec<u8>, &'static str> {
    ordinary(&file, false)?;
    let mut bytes = Vec::new();
    file.take(max as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| DENIED)?;
    if bytes.len() > max {
        Err(DENIED)
    } else {
        Ok(bytes)
    }
}

fn read_record(name: &str, max: usize) -> Result<Vec<u8>, &'static str> {
    let file = OpenOptions::new()
        .read(true)
        .share_mode(SHARE_READ | SHARE_DELETE)
        .custom_flags(OPEN_REPARSE_POINT)
        .open(Path::new(ROOT).join(name))
        .map_err(|_| DENIED)?;
    contents(file, max)
}

fn approved_profile() -> Result<(String, Vec<u8>), &'static str> {
    let profile = read_record("profile.json", 65536)?;
    let digest = format!("{:x}", Sha256::digest(&profile));
    let approval = read_record("approved.txt", 256)?;
    if std::str::from_utf8(&approval).map_err(|_| DENIED)?.trim() != digest {
        return Err(DENIED);
    }
    Ok((digest, profile))
}

fn consume(key: &str, digest: &str) -> Result<(), &'static str> {
    let dir = Path::new(ROOT).join("tokens");
    let _directory = pin_directory(&dir)?;
    // A abertura exclusiva reserva o ficheiro e o Windows apaga-o ao fechar.
    let file = OpenOptions::new()
        .read(true)
        .share_mode(0)
        .custom_flags(DELETE_ON_CLOSE | OPEN_REPARSE_POINT)
        .open(dir.join(format!("{key}.json")))
        .map_err(|_| DENIED)?;
    let token: Token = serde_json::from_slice(&contents(file, 1024)?).map_err(|_| DENIED)?;
    let now = unix_time()?;
    if token.profile != digest || token.expires <= now || token.expires - now > 30 {
        return Err(DENIED);
    }
    // A criação exclusiva impede reutilizar o mesmo nome após recriar o JSON.
    File::create_new(dir.join(format!("{key}.used"))).map_err(|_| DENIED)?;
    Ok(())
}

pub struct Permit {
    digest: String,
    expires: u64,
    deadline: Instant,
    _directories: Vec<File>,
    _job: OwnedHandle,
}

impl Permit {
    pub fn claim() -> Result<Self, &'static str> {
        let start = Instant::now();
        let mut args = std::env::args_os().skip(1);
        let key = args
            .next()
            .and_then(|v| v.into_string().ok())
            .ok_or(DENIED)?;
        if args.next().is_some()
            || key.len() != 64
            || !key.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
        {
            return Err(DENIED);
        }
        let paths: Vec<_> = Path::new(ROOT).ancestors().collect();
        let directories = paths
            .into_iter()
            .rev()
            .map(pin_directory)
            .collect::<Result<Vec<_>, _>>()?;
        let (digest, bytes) = approved_profile()?;
        let profile: Profile = serde_json::from_slice(&bytes).map_err(|_| DENIED)?;
        let now = unix_time()?;
        if profile.id != PROFILE || profile.expires <= now {
            return Err(DENIED);
        }
        let mut exe =
            File::open(std::env::current_exe().map_err(|_| DENIED)?).map_err(|_| DENIED)?;
        let mut hash = Sha256::new();
        io::copy(&mut exe, &mut hash).map_err(|_| DENIED)?;
        if format!("{:x}", hash.finalize()) != profile.exe {
            return Err(DENIED);
        }
        let job = limited_job()?;
        consume(&key, &digest)?;
        let deadline = start + super::DEADLINE.min(Duration::from_secs(profile.expires - now));
        Ok(Self {
            digest,
            expires: profile.expires,
            deadline,
            _directories: directories,
            _job: job,
        })
    }

    pub fn check(&self) -> Result<(), &'static str> {
        if approved_profile()?.0 == self.digest
            && unix_time()? < self.expires
            && Instant::now() < self.deadline
        {
            Ok(())
        } else {
            Err(DENIED)
        }
    }
}

// Disposição binária de JOBOBJECT_EXTENDED_LIMIT_INFORMATION (winnt.h).
#[repr(C)]
#[derive(Default)]
struct BasicLimits {
    process_time: i64,
    job_time: i64,
    flags: u32,
    min_working_set: usize,
    max_working_set: usize,
    max_processes: u32,
    affinity: usize,
    priority: u32,
    scheduling: u32,
}

#[repr(C)]
#[derive(Default)]
struct ExtendedLimits {
    basic: BasicLimits,
    io_counters: [u64; 6],
    process_memory: usize,
    job_memory: usize,
    peak_process_memory: usize,
    peak_job_memory: usize,
}

#[link(name = "kernel32")]
unsafe extern "system" {
    fn CreateJobObjectW(attributes: *const c_void, name: *const u16) -> *mut c_void;
    fn SetInformationJobObject(job: *mut c_void, class: i32, data: *const c_void, size: u32)
    -> i32;
    fn AssignProcessToJobObject(job: *mut c_void, process: *mut c_void) -> i32;
    fn GetCurrentProcess() -> *mut c_void;
    fn GetLastError() -> u32;
    fn SetLastError(code: u32);
}

fn limited_job() -> Result<OwnedHandle, &'static str> {
    let name: Vec<_> = "Global\\VVLab-M24-Play-v1\0".encode_utf16().collect();
    // O nome global reserva uma sessão entre todos os ambientes de trabalho.
    let (handle, error) = unsafe {
        SetLastError(0);
        let handle = CreateJobObjectW(std::ptr::null(), name.as_ptr());
        (handle, GetLastError())
    };
    if handle.is_null() {
        return Err(RESOURCE_ERROR);
    }
    // CreateJobObjectW devolve uma referência que pertence ao chamador.
    let job = unsafe { OwnedHandle::from_raw_handle(handle) };
    if error == 183 {
        return Err(RESOURCE_ERROR);
    } // ERROR_ALREADY_EXISTS
    let limits = ExtendedLimits {
        basic: BasicLimits {
            flags: 0x200 | 0x8, // JOB_MEMORY | ACTIVE_PROCESS
            max_processes: 1,
            ..Default::default()
        },
        job_memory: 256 * 1024 * 1024,
        ..Default::default()
    };
    let cpu: [u32; 2] = [0x1 | 0x4, 1500]; // ENABLE | HARD_CAP, em centésimos de 1 %.
    // As estruturas vivem até ao fim das chamadas. A associação só ocorre
    // depois de o Windows aceitar ambos os limites.
    let configured = unsafe {
        SetInformationJobObject(
            job.as_raw_handle(),
            9,
            (&raw const limits).cast(),
            size_of_val(&limits) as u32,
        ) != 0
            && SetInformationJobObject(
                job.as_raw_handle(),
                15,
                cpu.as_ptr().cast(),
                size_of_val(&cpu) as u32,
            ) != 0
            && AssignProcessToJobObject(job.as_raw_handle(), GetCurrentProcess()) != 0
    };
    if configured {
        Ok(job)
    } else {
        Err(RESOURCE_ERROR)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resources_without_engine() {
        // Uma pasta que existe em qualquer computador; a pasta de dados só existe onde há sessões.
        let _dirs = Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .map(pin_directory)
            .collect::<Result<Vec<_>, _>>()
            .unwrap();
        let _job = limited_job().unwrap();
        assert!(limited_job().is_err());
    }
}
