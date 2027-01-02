# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# BigFix Master Class
# See the LICENSE and NOTICE files in the project root for license text and attribution.

from pathlib import Path

import pytest

from Get.get_loop_health import collection_scope_sentence, discover_collection_scope


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
@pytest.mark.parametrize("filtered", [True, False])
def test_scope_from_collector_output(tmp_path: Path, encoding: str, filtered: bool):
    # Windows PowerShell can prefix the JSON with a UTF-8 byte order mark.
    # A current sidecar must win even when an older log remains in the folder.
    capture = tmp_path / "Client_Loop_01-02-2027_1501.xml"
    capture.touch()
    (tmp_path / "top10_script_execution.log").write_text(
        'Scope: group="Old group"; in_scope=2; total=12\n', encoding="utf-8"
    )
    content = (
        '{"group":"Montréal","group_id":"19","in_scope":"1","total":"8",'
        '"scoped_by":"group_id"}'
        if filtered
        else '{"group":"","group_id":"","in_scope":"8","total":"8","scoped_by":"deployment"}'
    )
    (tmp_path / "collection-scope.json").write_text(content, encoding=encoding)

    scope = discover_collection_scope(capture)
    assert scope is not None
    assert scope.is_filtered is filtered
    assert scope.in_scope == ("1" if filtered else "8")
    assert scope.total == "8"
    assert scope.group == ("Montréal" if filtered else "")
    assert scope.group_id == ("19" if filtered else "")
    note = collection_scope_sentence(scope)
    assert "Old group" not in note
    if filtered:
        assert "Montréal" in note and "19" in note and "1 of 8" in note
    else:
        assert "every computer" in note
