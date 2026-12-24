import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from odin.cloudinary import CloudinaryAsset, delete_file, upload_file


class CloudinaryTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(
            CLOUDINARY_CLOUD_NAME="test-cloud",
            CLOUDINARY_API_KEY="test-key",
            CLOUDINARY_API_SECRET="test-secret",
            MAX_UPLOAD_BYTES=10,
        )

    @patch("odin.cloudinary.uploader.upload")
    @patch("odin.cloudinary.cloudinary.config")
    @patch("odin.cloudinary.settings")
    def test_upload_file_returns_asset_metadata(
        self, settings_mock, config_mock, upload_mock
    ):
        settings_mock.return_value = self.settings
        upload_mock.return_value = {
            "public_id": "docs/sample",
            "secure_url": "https://res.cloudinary.com/test/sample.pdf",
            "resource_type": "raw",
        }

        with tempfile.NamedTemporaryFile() as temp_file:
            asset = upload_file(temp_file.name, folder="docs")

        self.assertEqual(
            asset,
            CloudinaryAsset(
                public_id="docs/sample",
                secure_url="https://res.cloudinary.com/test/sample.pdf",
                resource_type="raw",
            ),
        )
        upload_mock.assert_called_once()
        self.assertEqual(upload_mock.call_args.kwargs, {
            "resource_type": "auto",
            "folder": "docs",
        })
        config_mock.assert_called_once_with(
            cloud_name="test-cloud",
            api_key="test-key",
            api_secret="test-secret",
            secure=True,
        )

    @patch("odin.cloudinary.uploader.destroy")
    @patch("odin.cloudinary.cloudinary.config")
    @patch("odin.cloudinary.settings")
    def test_delete_file_reports_deleted_and_missing_assets(
        self, settings_mock, config_mock, destroy_mock
    ):
        settings_mock.return_value = self.settings
        destroy_mock.side_effect = [{"result": "ok"}, {"result": "not found"}]

        self.assertTrue(delete_file("docs/sample", "raw"))
        self.assertFalse(delete_file("docs/missing", "raw"))
        self.assertEqual(destroy_mock.call_args.kwargs, {"resource_type": "raw"})
        self.assertEqual(destroy_mock.call_count, 2)
        config_mock.assert_called()

    @patch("odin.cloudinary.settings")
    def test_upload_file_rejects_files_over_configured_limit(self, settings_mock):
        settings_mock.return_value = self.settings
        self.settings.MAX_UPLOAD_BYTES = 1

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "larger.bin"
            path.write_bytes(b"xx")
            with self.assertRaises(ValueError):
                upload_file(path)


if __name__ == "__main__":
    unittest.main()
