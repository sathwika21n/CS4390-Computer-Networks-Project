import hashlib
import pathlib
import socket
import subprocess
import tempfile
import time
import unittest


TRACKER = pathlib.Path(__file__).resolve().parents[1] / 'tracker'
HOST = '127.0.0.1'


class TrackerRanges(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = pathlib.Path(workspace.name)
        with socket.socket() as listener:
            listener.bind((HOST, 0))
            self.port = listener.getsockname()[1]
        (self.root / 'sconfig').write_text(f'{self.port}\ntracks\n60\n')
        tracker = subprocess.Popen([TRACKER], cwd=self.root, stdout=subprocess.DEVNULL)

        def stop_tracker():
            tracker.terminate()
            tracker.wait(timeout=5)

        self.addCleanup(stop_tracker)
        deadline = time.monotonic() + 5
        while True:
            try:
                self.request('<REQ LIST>')
                break
            except ConnectionRefusedError:
                if tracker.poll() is not None or time.monotonic() >= deadline:
                    raise
                time.sleep(0.02)
        digest = hashlib.md5(b'x' * 100).hexdigest()
        self.assertEqual(self.request(f'<createtracker file 100 demo {digest} {HOST} 9100>'),
                         b'<createtracker succ>\n')

    def request(self, command):
        with socket.create_connection((HOST, self.port), timeout=5) as conn:
            conn.sendall(command.encode() + b'\n')
            with conn.makefile('rb') as stream:
                return stream.read()

    def advertise(self, first, last):
        result = self.request(f'<updatetracker file {first} {last} {HOST} 9101>')
        self.assertEqual(result, b'<updatetracker file succ>\n')

    def ranges(self):
        reply = self.request('<GET file.track >')
        head = b'<REP GET BEGIN>\n'
        self.assertTrue(reply.startswith(head))
        payload, footer = reply[len(head):].rsplit(b'\n<REP GET END ', 1)
        self.assertEqual(footer, hashlib.md5(payload).hexdigest().encode() + b'>\n')
        return {tuple(map(int, row.split(b':')[1:4])) for row in payload.splitlines()[5:]}

    def test_disjoint_ranges(self):
        self.advertise(0, 9)
        self.advertise(20, 29)
        self.assertEqual(self.ranges(), {(9100, 0, 99), (9101, 0, 9), (9101, 20, 29)})

    def test_overlapping_and_adjacent_ranges(self):
        self.advertise(0, 9)
        self.advertise(5, 15)
        self.advertise(16, 100)
        self.assertEqual(self.ranges(), {(9100, 0, 99), (9101, 0, 99)})

    def test_update_does_not_revive_expired_rows(self):
        path = self.root / 'tracks/file.track'
        stamp = int(time.time()) - 120
        with path.open('a') as rows:
            rows.write(f'{HOST}:9101:0:9:{stamp}\n{HOST}:9102:10:19:{stamp}\n')
        self.advertise(20, 29)
        self.assertNotIn(str(stamp), path.read_text())
        self.assertEqual(self.ranges(), {(9100, 0, 99), (9101, 20, 29)})


if __name__ == '__main__':
    unittest.main()
