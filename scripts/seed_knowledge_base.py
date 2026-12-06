from pathlib import Path

from app import db

KNOWLEDGE_BASE = Path(__file__).resolve().parent.parent / "knowledge_base"


def parse(path: Path) -> list[tuple[str, str, str]]:
    """Split a file into (section, title, content) rows, one per ## heading."""
    chunks = path.read_text().split("\n## ")[1:]  # skip the preamble
    rows = []
    for chunk in chunks:
        title, _, content = chunk.partition("\n")
        rows.append((path.stem, title.strip(), content.strip()))
    return rows


with db.connect() as conn:
    for path in sorted(KNOWLEDGE_BASE.glob("*.md")):
        rows = parse(path)
        for section, title, content in rows:
            conn.execute(
                """
                insert into knowledge_base (section, title, content)
                values (%s, %s, %s)
                on conflict (section, title) do update
                  set content = excluded.content, updated_at = now()
                """,
                (section, title, content),
            )
        print(f"{path.stem}: {len(rows)} entries")
