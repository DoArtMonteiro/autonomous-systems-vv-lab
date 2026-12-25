"""Verifica o ensaio local por leitura. Nunca inicia o motor."""
from hashlib import sha256
import json
from pathlib import Path
import unittest


class RecordedDrive(unittest.TestCase):
    def test_trial(self):
        data = Path("D:/Dev/Artifacts/vv-lab/m23/trial.jsonl").read_bytes()
        self.assertEqual(sha256(data).hexdigest(),
                         "6139d194bf03cb44323b9d89c64d3a9c61f427279812db6760994b618ef6c310")
        pairs = [json.loads(line) for line in data.splitlines()]
        frames = [p["frame"] for p in pairs]
        self.assertEqual([f["tick"] for f in frames], list(range(81)))
        for previous, pair in zip(frames, pairs[1:]):
            cmd, frame = pair["command"], pair["frame"]
            for field in ("goal_x", "goal_y", "mode", "traction_loss"):
                self.assertEqual(cmd[field], frame[field])
            distance = sum(abs(previous[k]-frame[k]) for k in ("x", "y"))
            self.assertEqual(distance, frame["distance_mm"])
            self.assertLessEqual(distance, 100)
        self.assertEqual(frames[15]["y"], 2300)
        self.assertEqual(frames[16]["mode"], "assist")
        self.assertGreater(frames[16]["x"], frames[15]["x"])
        self.assertNotEqual(frames[25]["goal_x"], frames[26]["goal_x"])
        self.assertEqual(frames[26]["mode"], "auto")
        self.assertEqual([f["tick"] for f in frames if f["traction_loss"]], list(range(34, 42)))
        for f in frames[34:42]:
            self.assertIsNotNone(f["requested_heading"])
            self.assertIsNone(f["heading"])
            self.assertEqual(f["distance_mm"], 0)
        self.assertGreater(frames[42]["distance_mm"], 0)
        self.assertEqual((frames[51]["x"], frames[51]["y"]), (3187, 2812))


if __name__ == "__main__":
    unittest.main()
