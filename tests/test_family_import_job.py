import json
from types import SimpleNamespace

from service.revit_job import (
    FAMILY_PARAMETERS_JOB_TYPE,
    FAMILY_PARAMETERS_PROJECT_ROOT_ENV,
    FAMILY_PARAMETERS_REQUEST_NAME,
    REVIT_2022_EXE,
    build_family_parameters_job,
    family_already_synchronized,
    jobs_directory,
    request_path,
    requested_family_ids,
    revit_2022_executable,
    revit_2022_launch_args,
    should_queue_family_for_read,
    split_family_batches,
    unfinished_family_ids,
    write_family_parameters_job,
)
from service.revit_runner import RevitRunner


def test_revit_launch_uses_only_revit_2022():
    assert revit_2022_executable() == r"C:\Program Files\Autodesk\Revit 2022\Revit.exe"
    assert REVIT_2022_EXE == revit_2022_executable()
    args = revit_2022_launch_args()
    assert args[0] == r"C:\Program Files\Autodesk\Revit 2022\Revit.exe"
    assert "Revit 2023" not in args[0]
    assert "Revit 2024" not in args[0]
    assert "/config" not in args


def test_runner_command_is_revit_2022_without_config(tmp_path):
    runner = RevitRunner(
        runner_config={
            "project_root": str(tmp_path),
            "request_path": str(tmp_path / "family_parameters.request.json"),
            "result_path": str(tmp_path / "job.family_parameters.result.json"),
            "timeout": 10,
        },
        revit_config={"params": {"file_id": "abc"}},
    )
    assert r"C:\Program Files\Autodesk\Revit 2022\Revit.exe" in runner.command
    assert "Revit 2023" not in runner.command
    assert "Revit 2024" not in runner.command
    assert "/config" not in runner.command


def test_worker_job_json_matches_family_parameters_plugin(tmp_path):
    job = build_family_parameters_job(
        job_id="batch_test",
        families=[
            {
                "file_id": "11111111-1111-1111-1111-111111111111",
                "family_path": r"C:\lib\Door.rfa",
                "parameters_config": r"C:\jobs\params_1.xml",
            },
            {
                "file_id": "22222222-2222-2222-2222-222222222222",
                "family_path": r"C:\lib\Window.rfa",
                "parameters_config": r"C:\jobs\params_2.xml",
            },
        ],
        access_mode="read",
        api_base_url="http://localhost:5000/",
        api_key="service-token",
        project_root=str(tmp_path),
        shared_parameter_file_path=r"C:\fop.txt",
    )
    assert job["job_type"] == FAMILY_PARAMETERS_JOB_TYPE
    assert job["unattended"]["exit_revit_after"] is True
    params = job["params"]
    assert params["file_id"] == "11111111-1111-1111-1111-111111111111"
    assert params["api_key"] == "service-token"
    assert params["api_base_url"] == "http://localhost:5000"
    assert params["access_mode"] == "read"
    assert "read_parameters" in params["actions"]
    assert "preview" in params["actions"]
    assert [item["file_id"] for item in params["families"]] == [
        "11111111-1111-1111-1111-111111111111",
        "22222222-2222-2222-2222-222222222222",
    ]
    assert "StartupApp" not in job
    assert FAMILY_PARAMETERS_PROJECT_ROOT_ENV == "FAMILY_PARAMETERS_PROJECT_ROOT"

    written = write_family_parameters_job(str(tmp_path), job)
    assert written.endswith(FAMILY_PARAMETERS_REQUEST_NAME)
    assert jobs_directory(str(tmp_path)).endswith(".agent/jobs") or jobs_directory(str(tmp_path)).endswith(".agent\\jobs")
    loaded = json.loads((tmp_path / ".agent" / "jobs" / FAMILY_PARAMETERS_REQUEST_NAME).read_text(encoding="utf-8"))
    assert loaded["params"]["api_key"] == "service-token"
    assert request_path(str(tmp_path)) == written


def test_read_queue_skips_missing_and_synchronized_with_category():
    missing = SimpleNamespace(status="missing", category_id=None)
    synced = SimpleNamespace(status="synchronized", category_id="cat-1")
    synced_no_category = SimpleNamespace(status="synchronized", category_id=None)
    pending = SimpleNamespace(status="pending", category_id=None)
    assert should_queue_family_for_read(missing) is False
    assert should_queue_family_for_read(synced) is False
    assert should_queue_family_for_read(synced_no_category) is True
    assert should_queue_family_for_read(pending) is True
    assert family_already_synchronized({"status": "synchronized", "category_id": "cat-1"}) is True
    assert family_already_synchronized({"status": "synchronized", "category_id": None}) is False


def test_read_from_storage_ids_keep_request_order_without_duplicates():
    assert requested_family_ids(None) == []
    assert requested_family_ids(SimpleNamespace()) == []
    assert requested_family_ids(
        SimpleNamespace(
            id="c9736bcd-2f2f-459b-9565-28482bf2f232",
            ids=[
                "5a5e584f-fbcb-4060-9534-c5ae02856100",
                "c9736bcd-2f2f-459b-9565-28482bf2f232",
                "985419f8-6fb7-4e44-90d5-3b61f1e2fa06",
            ],
        )
    ) == [
        "c9736bcd-2f2f-459b-9565-28482bf2f232",
        "5a5e584f-fbcb-4060-9534-c5ae02856100",
        "985419f8-6fb7-4e44-90d5-3b61f1e2fa06",
    ]


def test_read_batches_use_one_revit_process_by_default():
    ids = [f"id-{index}" for index in range(3)]
    batches = split_family_batches(ids)
    assert batches == [ids]


def test_split_family_batches_keeps_every_id():
    ids = [f"id-{index}" for index in range(7)]
    batches = split_family_batches(ids, worker_count=3)
    assert len(batches) == 3
    flattened = [family_id for batch in batches for family_id in batch]
    assert sorted(flattened) == sorted(ids)
    assert unfinished_family_ids(
        ["a", "b", "c"],
        {"completed": [{"file_id": "a", "status": "ok"}]},
    ) == ["b", "c"]
