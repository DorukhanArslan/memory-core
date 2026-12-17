from memory_remains.index.cjk_chars import estimate_string_chars
from memory_remains.index.chunking import attach_memory_headings, chunk_markdown


def test_chunk_markdown_preserves_line_ranges():
    text = "# Title\none two three\nfour five six\n"
    chunks = chunk_markdown("MEMORY.md", text, target_tokens=3, overlap_tokens=1)
    assert chunks[0].path == "MEMORY.md"
    assert chunks[0].start_line == 1
    assert chunks[0].end_line >= 1
    assert chunks[0].text


def test_published_heading_runs_respect_overlap_and_weighted_size():
    def prepare(text, overlap):
        base = chunk_markdown("memory/notes.md", text, target_tokens=8, overlap_tokens=overlap)
        return [c.text for c in attach_memory_headings(base, text, 8)]

    section = "## Quasar schedule\nSaffron opens the north gate."
    assert any(section in chunk for chunk in prepare("## Irrigation overview\n" + section, 2))
    heading = "# " + "科" * 7
    chunks = prepare("\n".join([heading] * 3), 0)
    assert chunks == [heading] * 3
    assert all(estimate_string_chars(chunk) <= 32 for chunk in chunks)
    # A split within a single long heading must retain its continuation.
    fragment = "# " + "a" * 32 + "\nBody"
    assert "".join(prepare(fragment, 0)) == fragment
