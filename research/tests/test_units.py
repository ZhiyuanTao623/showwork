from django.core.files.base import ContentFile
from django.core.files.storage import storages
from django.test import SimpleTestCase, TestCase, override_settings

from accounts.models import User
from research.models import StoredFile, parse_tags
from research.previews import MAX_COLS, MAX_ROWS, csv_preview
from research.validators import file_extension, https_url_error, sanitize_filename, upload_name_error


class ValidatorTest(SimpleTestCase):
    def test_https_urls(self):
        self.assertIsNone(https_url_error("https://example.org/data.csv"))
        self.assertIsNone(https_url_error("https://huggingface.co/org/model/tree/abc123"))
        for bad in (
            "",
            "http://example.org",
            "ftp://x.org/a",
            "javascript:alert(1)",
            "https://u:p@x.org",
            "https://",
            "example.org/data",
            "https://" + "a" * 2001 + ".org",
        ):
            self.assertIsNotNone(https_url_error(bad), bad)

    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename("../../etc/passwd"), "passwd")
        self.assertEqual(sanitize_filename("C:\\Users\\me\\data.csv"), "data.csv")
        self.assertEqual(sanitize_filename('bad<>:"|?*name.csv'), "bad_name.csv")
        self.assertEqual(sanitize_filename("...hidden"), "hidden")
        long = sanitize_filename("x" * 300 + ".parquet")
        self.assertLessEqual(len(long), 180)
        self.assertTrue(long.endswith(".parquet"))

    def test_upload_policy(self):
        self.assertIsNone(upload_name_error("data.csv"))
        self.assertIsNone(upload_name_error("model.safetensors"))
        self.assertIsNotNone(upload_name_error("noext"))
        self.assertIsNotNone(upload_name_error("run.exe"))
        self.assertEqual(file_extension("archive.tar.gz"), "gz")

    @override_settings(PROOF_ALLOWED_UPLOAD_EXTENSIONS=["csv"])
    def test_upload_policy_is_configurable(self):
        self.assertIsNotNone(upload_name_error("notes.txt"))

    def test_parse_tags(self):
        self.assertEqual(parse_tags("Machine Learning, #NLP, nlp, , a/b"), ["machine-learning", "nlp", "ab"])
        self.assertEqual(len(parse_tags(",".join(f"t{i}" for i in range(20)))), 8)


class CsvPreviewTest(TestCase):
    def make(self, name, content):
        user = User.objects.create_user("previewer", password="x" * 12)
        record = StoredFile.objects.create(
            owner=user, original_name=name, size=len(content), status=StoredFile.Status.READY
        )
        storages["private"].save(record.key, ContentFile(content))
        return record

    def test_preview_is_bounded(self):
        header = ",".join(f"c{i}" for i in range(30))
        rows = "\n".join(",".join(str(r * c) for c in range(30)) for r in range(100))
        preview = csv_preview(self.make("wide.csv", (header + "\n" + rows).encode()), storages["private"])
        self.assertEqual(len(preview.header), MAX_COLS)
        self.assertEqual(len(preview.rows), MAX_ROWS)
        self.assertTrue(preview.more_rows)
        self.assertTrue(preview.more_columns)

    def test_non_tabular_formats_are_not_previewed(self):
        self.assertIsNone(csv_preview(self.make("notes.json", b'{"a": 1}'), storages["private"]))

    def test_tsv_and_bom(self):
        preview = csv_preview(self.make("t.tsv", "\ufeffa\tb\n1\t2\n".encode()), storages["private"])
        self.assertEqual(preview.header, ["a", "b"])
        self.assertEqual(preview.rows, [["1", "2"]])
