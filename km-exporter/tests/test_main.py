"""Tests for km_exporter.__main__ — CLI dispatcher."""
from __future__ import annotations

import sys
from unittest.mock import MagicMock, patch

import pytest

from km_exporter.__main__ import _graph_cmd, main


# ---------------------------------------------------------------------------
# Test graph rebuild command
# ---------------------------------------------------------------------------

def test_graph_rebuild_calls_rebuild_from_manifest(tmp_path) -> None:
    """CLI 'graph rebuild' should call rebuild_from_manifest with settings paths."""
    with patch("km_exporter.config.Settings") as mock_settings_class:
        with patch("km_exporter.graph.rebuild_from_manifest") as mock_rebuild, \
             patch("km_exporter.graph.write_graph_json") as mock_write_json:
            mock_settings = MagicMock()
            mock_settings.graph_db_path = "/tmp/graph.db"
            mock_settings.manifest_path = "/tmp/manifest.jsonl"
            mock_settings.graph_json_path = "/tmp/graph.json"
            mock_settings_class.from_env.return_value = mock_settings

            _graph_cmd(["rebuild"])

            mock_rebuild.assert_called_once_with("/tmp/graph.db", "/tmp/manifest.jsonl")
            mock_write_json.assert_called_once_with("/tmp/graph.db", "/tmp/graph.json")


def test_graph_rebuild_no_args_calls_rebuild_from_manifest(tmp_path) -> None:
    """CLI 'graph' with no args defaults to rebuild."""
    with patch("km_exporter.config.Settings") as mock_settings_class:
        with patch("km_exporter.graph.rebuild_from_manifest") as mock_rebuild, \
             patch("km_exporter.graph.write_graph_json"):
            mock_settings = MagicMock()
            mock_settings.graph_db_path = "/tmp/graph.db"
            mock_settings.manifest_path = "/tmp/manifest.jsonl"
            mock_settings.graph_json_path = "/tmp/graph.json"
            mock_settings_class.from_env.return_value = mock_settings

            _graph_cmd([])

            mock_rebuild.assert_called_once_with("/tmp/graph.db", "/tmp/manifest.jsonl")


# ---------------------------------------------------------------------------
# Test graph query command
# ---------------------------------------------------------------------------

def test_graph_query_calls_search(tmp_path, capsys) -> None:
    """CLI 'graph query term' should call GraphStore.search and print results."""
    with patch("km_exporter.config.Settings") as mock_settings_class:
        with patch("km_exporter.graph.GraphStore") as mock_graph_class:
            mock_settings = MagicMock()
            mock_settings.graph_db_path = "/tmp/graph.db"
            mock_settings_class.from_env.return_value = mock_settings

            mock_graph = MagicMock()
            mock_results = [{"note_id": "n1", "title": "Test Note"}]
            mock_graph.search.return_value = mock_results
            mock_graph_class.return_value = mock_graph

            _graph_cmd(["query", "test", "term"])

            mock_graph_class.assert_called_once_with("/tmp/graph.db")
            mock_graph.search.assert_called_once_with("test term")
            mock_graph.close.assert_called_once()

            captured = capsys.readouterr()
            assert str(mock_results[0]) in captured.out


def test_graph_query_multiple_terms(tmp_path) -> None:
    """CLI 'graph query' should join multiple terms with spaces."""
    with patch("km_exporter.config.Settings") as mock_settings_class:
        with patch("km_exporter.graph.GraphStore") as mock_graph_class:
            mock_settings = MagicMock()
            mock_settings.graph_db_path = "/tmp/graph.db"
            mock_settings_class.from_env.return_value = mock_settings

            mock_graph = MagicMock()
            mock_graph.search.return_value = []
            mock_graph_class.return_value = mock_graph

            _graph_cmd(["query", "foo", "bar", "baz"])

            mock_graph.search.assert_called_once_with("foo bar baz")


# ---------------------------------------------------------------------------
# Test invalid subcommands
# ---------------------------------------------------------------------------

def test_graph_unknown_subcommand_exits(tmp_path) -> None:
    """CLI 'graph unknown' should print usage and exit with code 1."""
    with patch("km_exporter.config.Settings") as mock_settings_class:
        mock_settings = MagicMock()
        mock_settings_class.from_env.return_value = mock_settings

        with pytest.raises(SystemExit) as exc_info:
            _graph_cmd(["unknown"])

        assert exc_info.value.code == 1


def test_graph_query_without_term_exits(tmp_path) -> None:
    """CLI 'graph query' without args should print usage and exit."""
    with patch("km_exporter.config.Settings") as mock_settings_class:
        mock_settings = MagicMock()
        mock_settings_class.from_env.return_value = mock_settings

        with pytest.raises(SystemExit) as exc_info:
            _graph_cmd(["query"])

        assert exc_info.value.code == 1


# ---------------------------------------------------------------------------
# Test main dispatcher
# ---------------------------------------------------------------------------

def test_main_with_graph_subcommand(tmp_path) -> None:
    """main() with 'graph' subcommand should call _graph_cmd."""
    with patch("km_exporter.__main__._graph_cmd") as mock_graph_cmd:
        with patch.object(sys, "argv", ["km_exporter", "graph", "rebuild"]):
            main()

            mock_graph_cmd.assert_called_once_with(["rebuild"])


def test_main_with_graph_query(tmp_path) -> None:
    """main() with 'graph query' should pass correct args to _graph_cmd."""
    with patch("km_exporter.__main__._graph_cmd") as mock_graph_cmd:
        with patch.object(sys, "argv", ["km_exporter", "graph", "query", "test"]):
            main()

            mock_graph_cmd.assert_called_once_with(["query", "test"])


def test_main_without_args_calls_run_main(tmp_path) -> None:
    """main() with no args should call run_main()."""
    with patch("km_exporter.__main__.run_main") as mock_run_main:
        with patch.object(sys, "argv", ["km_exporter"]):
            main()

            mock_run_main.assert_called_once()


def test_main_with_other_args_calls_run_main(tmp_path) -> None:
    """main() with non-graph args should call run_main()."""
    with patch("km_exporter.__main__.run_main") as mock_run_main:
        with patch.object(sys, "argv", ["km_exporter", "other", "args"]):
            main()

            mock_run_main.assert_called_once()
