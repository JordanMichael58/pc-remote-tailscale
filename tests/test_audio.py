"""The PC's sound on the phone: the downmix, the shared capture, and the stream a paired phone gets."""
import http.client
import struct
import time
import unittest
from array import array

from pcremote.audio import Loopback, to_mono16
from tests.test_server import LOCAL, IpHandler, ServerBase


def tone(keep_going):
    """A stand-in capture: a tiny piece every 5 ms while someone listens (never the real speakers in a test)."""
    n = 0
    while keep_going():
        n += 1
        yield 24000, struct.pack("<2h", n, -n)
        time.sleep(0.005)


class DownmixTest(unittest.TestCase):
    def test_float_stereo_48k_becomes_16bit_mono_24k(self):
        raw = array("f", [1.0, 1.0, 0.0, 0.0, -0.5, -0.5, -0.5, -0.5, 0.25, -0.25]).tobytes()  # 5 frames, odd count
        self.assertEqual(list(array("h", to_mono16(raw, 2, True, 32, 2))), [16383, -16383])  # pairs averaged
        out = array("h", to_mono16(array("h", [32767, 32767, -32768, -32768]).tobytes(), 2, False, 16, 1))
        self.assertEqual(list(out), [32766, -32767])
        self.assertEqual(to_mono16(array("f", [3.0, 3.0]).tobytes(), 2, True, 32, 1), struct.pack("<h", 32767))  # clipped

    def test_the_capture_runs_only_while_someone_listens(self):
        loop = Loopback(capture=tone)
        q = loop.listen()
        self.assertEqual(q.get(timeout=2), (24000, struct.pack("<2h", 1, -1)))
        loop.leave(q)
        for _ in range(100):
            if loop.thread is None:
                break
            time.sleep(0.01)
        self.assertIsNone(loop.thread)

    def test_a_capture_error_is_kept_for_the_phone(self):
        def broken(keep_going):
            raise OSError("no speakers")
            yield  # makes this a generator

        loop = Loopback(capture=broken)
        with self.assertLogs("pcremote.audio", "WARNING"):
            loop.listen()
            loop.thread.join(2)
        self.assertEqual(loop.error, "no speakers")


class SoundStreamTest(ServerBase):
    def test_a_paired_phone_hears_the_pc_and_a_stranger_gets_403(self):
        self.srv.loopback = Loopback(capture=tone)
        self.assertEqual(self.req("GET", "/api/audio", ip=self.PHONE)[0], 403)
        cookie = self.paired()
        IpHandler.ip = self.PHONE
        conn = http.client.HTTPConnection(LOCAL, self.port, timeout=5)
        try:
            conn.request("GET", "/api/audio", headers=cookie)
            resp = conn.getresponse()
            self.assertEqual((resp.status, resp.getheader("Content-Type")), (200, "application/octet-stream"))
            n, rate = struct.unpack("<II", resp.read(8))
            self.assertEqual((n, rate, len(resp.read(n))), (4, 24000, 4))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
