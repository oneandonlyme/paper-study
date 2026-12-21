"""시험용 작은 PDF 생성(외부 도구 없이). 쪽마다 Helvetica 글자 몇 줄."""


def make_pdf(pages, links=None):
    """pages: 쪽별 글 줄 목록의 목록(ASCII) → PDF 바이트.
    links: {쪽 번호(0부터): [(x0, y0, x1, y1, (r, g, b), 글), …]} — 글을 그 자리에 쓰고, 같은 사각형(PDF 좌표, 왼쪽 아래 원점)에
    테두리 1이 있는 내부 링크 주석을 단다(LaTeX hyperref의 빨강·연두 상자와 같은 꼴)."""
    links = links or {}
    objs = []

    def add(body):
        objs.append(body)
        return len(objs)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    pages_id = len(objs) + 1 + sum(2 + len(links.get(n, [])) for n in range(len(pages)))   # 쪽마다 주석들·내용·쪽 객체 다음 번호
    kids = []
    for n, lines in enumerate(pages):
        ops = ["BT", "/F1 18 Tf", "72 720 Td", "24 TL"]
        for line in lines:
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"({safe}) Tj T*")
        ops.append("ET")
        spec = links.get(n, [])
        for x0, y0, _x1, _y1, _rgb, text in spec:
            ops += ["BT", "/F1 10 Tf", f"1 0 0 1 {x0 + 2} {y0 + 3} Tm", f"({text}) Tj", "ET"]
        page_id = len(objs) + len(spec) + 2                 # 주석들·내용 다음이 이 쪽 객체
        annots = [add(b"<< /Type /Annot /Subtype /Link /Rect [%d %d %d %d] /Border [0 0 1] /C [%s] /Dest [%d 0 R /Fit] >>"
                      % (x0, y0, x1, y1, " ".join(map(str, rgb)).encode(), page_id)) for x0, y0, x1, y1, rgb, _t in spec]
        stream = "\n".join(ops).encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                        b"/Resources << /Font << /F1 %d 0 R >> >>%s >>"
                        % (pages_id, content, font, b" /Annots [%s]" % b" ".join(b"%d 0 R" % a for a in annots) if annots else b"")))
        assert kids[-1] == page_id
    assert add(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))) \
        == pages_id
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, xref)
    return bytes(out)
