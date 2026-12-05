"""End-to-end tests for the local Web UI, using a stub engine.

Run with::

    python webapp/test_webapp.py -v

The tests never touch the real ``run_enum.py`` and never access the network.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

WEBAPP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = WEBAPP_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from webapp.app import create_app  # noqa: E402

STUB_ENGINE = WEBAPP_DIR / "_stub_engine.py"
FIXTURE_CIF = WEBAPP_DIR / "_fixtures" / "sr3sio5_test.cif"
FIXTURE_BYTES = FIXTURE_CIF.read_bytes()
JOB_ID_RE = re.compile(r"^[0-9a-f]{12}$")
POLL_TIMEOUT = 90.0


def _job_id_from_response(response) -> str:
    location = response.headers.get("Location", "")
    job_id = location.rstrip("/").split("/")[-1]
    if not JOB_ID_RE.match(job_id):
        raise AssertionError(f"unexpected redirect location: {location!r}")
    return job_id


class WebUITestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_root = Path(tempfile.mkdtemp(prefix="sr3sio5_webtest_"))
        cls.runs_dir = cls.temp_root / "runs"
        cls.app = create_app(
            {
                "RUNS_DIR": str(cls.runs_dir),
                "ENGINE_CMD": [sys.executable, str(STUB_ENGINE)],
                "TESTING": True,
            }
        )
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.temp_root, ignore_errors=True)

    # -- helpers -----------------------------------------------------------
    def _form(self, filename="sr3sio5_test.cif", content: bytes | None = None, **overrides):
        data = {
            "server_path": "",
            "na": "1",
            "nb": "1",
            "nc": "1",
            "compensation": "vacancy",
            "dopant_element": ["Eu", "Ba"],
            "dopant_valence": ["3", "2"],
            "dopant_value": ["2", "2"],
            "dopant_unit": ["count", "count"],
            "adv_formats": "cif,xsd",
        }
        data.update(overrides)
        data["structure_file"] = (
            io.BytesIO(FIXTURE_BYTES if content is None else content),
            filename,
        )
        return data

    def _submit(self, data):
        return self.client.post(
            "/run",
            data=data,
            content_type="multipart/form-data",
            follow_redirects=False,
        )

    def _meta(self, job_id: str) -> dict:
        return json.loads(
            (self.runs_dir / job_id / "meta.json").read_text(encoding="utf-8")
        )

    def _wait(self, job_id: str, timeout: float = POLL_TIMEOUT) -> dict:
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            response = self.client.get(f"/api/jobs/{job_id}")
            self.assertEqual(response.status_code, 200)
            last = response.get_json()
            if last["status"] in ("done", "error"):
                return last
            time.sleep(0.05)
        raise AssertionError(f"job {job_id} did not finish: {last}")

    def _submit_and_wait(self, data) -> tuple[str, dict]:
        response = self._submit(data)
        self.assertEqual(response.status_code, 303, response.get_data(as_text=True))
        job_id = _job_id_from_response(response)
        payload = self._wait(job_id)
        return job_id, payload

    # -- front page --------------------------------------------------------
    def test_index_renders_chinese_form(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        for token in (
            "掺杂构型枚举",
            "结构输入",
            "超胞大小",
            "掺杂元素",
            "电荷补偿",
            "高级选项",
            "开始枚举",
        ):
            self.assertIn(token, html)
        # default dopant rows: Eu3+ and Ba2+
        self.assertIn('value="Eu"', html)
        self.assertIn('value="Ba"', html)
        self.assertIn('name="dopant_unit"', html)
        self.assertIn("at%（相对 Sr 位）", html)
        self.assertIn('id="dopant-row-template"', html)
        self.assertIn('id="add-dopant-row"', html)
        # no external resources
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    def test_static_assets_no_external_urls(self):
        for path in list((WEBAPP_DIR / "templates").glob("*.html")) + list(
            (WEBAPP_DIR / "static").glob("*")
        ):
            text = path.read_text(encoding="utf-8", errors="replace")
            self.assertNotIn("http://", text, f"{path} references an external URL")
            self.assertNotIn("https://", text, f"{path} references an external URL")

    # -- successful run ----------------------------------------------------
    def test_successful_run_status_and_downloads(self):
        job_id, payload = self._submit_and_wait(self._form())
        self.assertEqual(payload["status"], "done")
        self.assertIsNone(payload["error"])
        self.assertTrue(payload["summary_present"])
        self.assertFalse(payload["refresh"])
        self.assertIn("enumerated 2 configurations", payload["log"])

        meta = self._meta(job_id)
        self.assertEqual(meta["exit_code"], 0)
        cmd = meta["cmd"]
        self.assertIn("--dopant", cmd)
        self.assertIn("Eu3+=2", cmd)
        self.assertIn("Ba2+=2", cmd)
        self.assertIn("--compensation", cmd)
        self.assertIn("vacancy", cmd)
        self.assertIn("--json-summary", cmd)

        response = self.client.get(f"/jobs/{job_id}")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        for token in (
            "结果概览",
            "Sr 位点分类",
            "构型列表",
            "sig0001",
            "stub warning",
            "下载整个运行目录",
            "配置清单 (CSV)",
        ):
            self.assertIn(token, html)

        csv_response = self.client.get(f"/jobs/{job_id}/download/configurations.csv")
        self.assertEqual(csv_response.status_code, 200)
        self.assertIn("sig0001", csv_response.get_data(as_text=True))
        csv_response.close()

        struct_response = self.client.get(
            f"/jobs/{job_id}/download/structures/conf_0001.cif"
        )
        self.assertEqual(struct_response.status_code, 200)
        struct_response.close()

        zip_response = self.client.get(f"/jobs/{job_id}/download.zip")
        self.assertEqual(zip_response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(zip_response.data)) as archive:
            names = set(archive.namelist())
        zip_response.close()
        self.assertIn("meta.json", names)
        self.assertIn("out/summary.json", names)
        self.assertIn("out/configurations.csv", names)
        self.assertTrue(any(name.startswith("upload/") for name in names))

        api = self.client.get(f"/api/jobs/{job_id}").get_json()
        self.assertEqual(api["status"], "done")
        self.assertTrue(api["summary_present"])

    def test_status_transitions_with_slow_engine(self):
        previous = os.environ.get("STUB_ENGINE_DELAY")
        os.environ["STUB_ENGINE_DELAY"] = "0.8"
        try:
            response = self._submit(self._form())
            self.assertEqual(response.status_code, 303)
            job_id = _job_id_from_response(response)
            payload = self.client.get(f"/api/jobs/{job_id}").get_json()
            self.assertIn(payload["status"], ("queued", "running"))
            self.assertTrue(payload["refresh"])
            final = self._wait(job_id)
            self.assertEqual(final["status"], "done")
        finally:
            if previous is None:
                os.environ.pop("STUB_ENGINE_DELAY", None)
            else:
                os.environ["STUB_ENGINE_DELAY"] = previous

    # -- at% conversion ----------------------------------------------------
    def test_at_percent_conversion_uses_sr_site_count(self):
        form = self._form(
            dopant_element=["Eu"],
            dopant_valence=["3"],
            dopant_value=["66.6667"],
            dopant_unit=["at%"],
        )
        job_id, payload = self._submit_and_wait(form)
        self.assertEqual(payload["status"], "done")
        meta = self._meta(job_id)
        self.assertEqual(meta["params"]["n_sr"], 3)  # fixture has 3 Sr sites
        self.assertEqual(meta["params"]["dopants"][0]["count"], 2)
        self.assertIn("Eu3+=2", meta["cmd"])

    def test_at_percent_converted_to_zero_is_rejected(self):
        form = self._form(
            dopant_element=["Eu"],
            dopant_valence=["3"],
            dopant_value=["1"],
            dopant_unit=["at%"],
        )
        response = self._submit(form)
        self.assertEqual(response.status_code, 400)
        self.assertIn("换算为 0 个原子", response.get_data(as_text=True))

    # -- engine error paths ------------------------------------------------
    def test_engine_input_error_exit_2(self):
        job_id, payload = self._submit_and_wait(
            self._form(filename="bad_input.xsd", content=b"STUB_FAIL\n")
        )
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "DOPANT_RATIO")
        self.assertIn("simulated input error", payload["stderr_tail"])

        page = self.client.get(f"/jobs/{job_id}")
        html = page.get_data(as_text=True)
        self.assertIn("运行出错", html)
        self.assertIn("simulated input error", html)
        self.assertIn("引擎报告的错误", html)

    def test_engine_crash_without_summary(self):
        job_id, payload = self._submit_and_wait(
            self._form(filename="crash_input.xsd", content=b"STUB_CRASH\n")
        )
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "ENGINE_NO_SUMMARY")
        self.assertIn("summary.json", payload["error"]["message"])
        self.assertIn("simulated crash", payload["stderr_tail"])
        page = self.client.get(f"/jobs/{job_id}").get_data(as_text=True)
        self.assertIn("没有生成 summary.json", page)
        self.assertIn("simulated crash", page)

    def test_missing_engine_script_is_reported(self):
        temp_root = Path(tempfile.mkdtemp(prefix="sr3sio5_webtest_missing_"))
        try:
            app = create_app(
                {
                    "RUNS_DIR": str(temp_root / "runs"),
                    "ENGINE_CMD": [sys.executable, str(WEBAPP_DIR / "_no_such_engine.py")],
                    "TESTING": True,
                }
            )
            client = app.test_client()
            response = client.post(
                "/run",
                data=self._form(),
                content_type="multipart/form-data",
                follow_redirects=False,
            )
            self.assertEqual(response.status_code, 303)
            job_id = _job_id_from_response(response)
            payload = client.get(f"/api/jobs/{job_id}").get_json()
            self.assertEqual(payload["status"], "error")
            self.assertEqual(payload["error"]["code"], "ENGINE_MISSING")
            html = client.get(f"/jobs/{job_id}").get_data(as_text=True)
            self.assertIn("找不到引擎脚本", html)
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

    # -- validation --------------------------------------------------------
    def test_validation_errors(self):
        response = self._submit(self._form(na="0"))
        self.assertEqual(response.status_code, 400)
        self.assertIn("超胞 a 方向倍数", response.get_data(as_text=True))

        response = self._submit(self._form(server_path=str(FIXTURE_CIF)))
        self.assertEqual(response.status_code, 400)
        self.assertIn("只选择一种结构来源", response.get_data(as_text=True))

        form = self._form()
        for key in ("dopant_element", "dopant_valence", "dopant_value", "dopant_unit"):
            form.pop(key)
        response = self._submit(form)
        self.assertEqual(response.status_code, 400)
        self.assertIn("至少需要添加一个掺杂元素", response.get_data(as_text=True))

        response = self._submit(self._form(adv_formats="cif,abc"))
        self.assertEqual(response.status_code, 400)
        self.assertIn("输出格式只能包含", response.get_data(as_text=True))

        response = self._submit(
            self._form(
                dopant_element=["Eu"],
                dopant_valence=["3"],
                dopant_value=["2"],
                dopant_unit=["at%"],
                server_path=str(self.temp_root),
            )
        )
        # both upload and server path -> rejected by the both-sources rule first
        self.assertEqual(response.status_code, 400)
        self.assertIn("只选择一种结构来源", response.get_data(as_text=True))

    def test_server_directory_with_at_percent_is_rejected(self):
        directory = self.temp_root / "struct_dir"
        directory.mkdir(exist_ok=True)
        form = self._form(
            server_path=str(directory),
            dopant_element=["Eu"],
            dopant_valence=["3"],
            dopant_value=["50"],
            dopant_unit=["at%"],
        )
        form.pop("structure_file")
        response = self._submit(form)
        self.assertEqual(response.status_code, 400)
        self.assertIn("必须是单个", response.get_data(as_text=True))

    # -- path traversal / unknown jobs ------------------------------------
    def test_download_path_traversal_is_rejected(self):
        job_id, payload = self._submit_and_wait(self._form())
        self.assertEqual(payload["status"], "done")
        attempts = [
            f"/jobs/{job_id}/download/..%2Fmeta.json",
            f"/jobs/{job_id}/download/%2e%2e%2f%2e%2e%2fmeta.json",
            f"/jobs/{job_id}/download/..%5Cmeta.json",
            f"/jobs/{job_id}/download/%2Fetc%2Fpasswd",
            f"/jobs/{job_id}/download/upload/anything.cif",
        ]
        for url in attempts:
            response = self.client.get(url, follow_redirects=True)
            self.assertIn(
                response.status_code,
                (400, 403, 404),
                f"path traversal {url!r} returned {response.status_code}",
            )
            self.assertNotIn(b"job_id", response.data)
            response.close()

    def test_unknown_job_and_bad_job_id(self):
        self.assertEqual(self.client.get("/jobs/does-not-exist").status_code, 404)
        self.assertEqual(self.client.get("/api/jobs/does-not-exist").status_code, 404)
        self.assertEqual(self.client.get("/jobs/../../etc").status_code, 404)
        self.assertEqual(self.client.get("/healthz").status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
