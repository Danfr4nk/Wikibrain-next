from test_entries import ArchiveFixture
from wikibrain.intake import object_path
from wikibrain.mirror import transfer


class MirrorTest(ArchiveFixture):
    def test_corrupt_snapshot_object_cannot_be_restored(self):
        mirror = self.root / "mirror"
        report = transfer("snapshot", self.state, mirror)
        path = object_path(mirror, next(iter(report["objects"])))
        path.chmod(0o600)
        path.write_bytes(b"corrupt")
        restored = self.root / "restored"
        with self.assertRaisesRegex(ValueError, "Object verification failed"):
            transfer("restore", mirror, restored)
        self.assertFalse(restored.exists())
