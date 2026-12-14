"""Offline native Job integration with a local Git response and counter environment."""

import asyncio
import json
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [sys.argv[1], sys.argv[2]]

from harbor.tasks.client import TaskClient
from runners.harbor_public_runtime import run
from runners.harbor_runtime import Sandbox


async def download(self, git_url, task_download_configs):
    """Provide only the local synthetic task at the requested cache destination.

    Args:
        self: Native Harbor task client.
        git_url: Frozen Git source.
        task_download_configs: Native Git download requests.

    Returns:
        Resolved revisions without a network request.
    """
    task, = task_download_configs
    assert git_url == "https://github.com/harbor-framework/harbor-datasets"
    assert task.source_path.name == "11"
    shutil.copytree(Path(sys.argv[2]) / "examples/harbor/counter", task.target_path)
    return {task.target_path: task.git_commit_id}


if __name__ == "__main__":
    with (patch.object(TaskClient, "_download_tasks_from_git_url", download),
          patch("harbor.environments.factory._load_environment_class", return_value=Sandbox),
          patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access"))):
        asyncio.run(run(json.load(sys.stdin), Path(sys.argv[3])))
