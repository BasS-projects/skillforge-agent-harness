import sys

from .runner import main as run_main


def main() -> None:
    """CLI dispatcher: handles 'graph' subcommand or runs default main."""
    if len(sys.argv) > 1 and sys.argv[1] == "graph":
        _graph_cmd(sys.argv[2:])
    else:
        run_main()


def _graph_cmd(args: list[str]) -> None:
    """Handle 'graph' subcommand: rebuild or query."""
    from .config import Settings
    from .graph import GraphStore, rebuild_from_manifest, write_graph_json

    settings = Settings.from_env()

    if not args or args[0] == "rebuild":
        print("Rebuilding graph from manifest...", flush=True)
        rebuild_from_manifest(settings.graph_db_path, settings.manifest_path)
        write_graph_json(settings.graph_db_path, settings.graph_json_path)
        print(f"Done. Graph JSON -> {settings.graph_json_path}", flush=True)
    elif args[0] == "query" and len(args) > 1:
        graph = GraphStore(settings.graph_db_path)
        results = graph.search(" ".join(args[1:]))
        for r in results:
            print(r)
        graph.close()
    else:
        print("Usage: python -m km_exporter [graph rebuild | graph query <fts-query>]", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
