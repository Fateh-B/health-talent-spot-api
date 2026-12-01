"""PDF généré à partir du profil structuré, sans fichier téléversé ni service externe."""

import textwrap
from datetime import date


def generate(profile, user, premium=False):
    lines = [
        "MEDHIRE — CURRICULUM VITAE",
        profile.get("name") or user.get("name", ""),
        profile.get("title", ""),
        " — ".join(filter(None, [profile.get("commune"), profile.get("location")])),
    ]
    lines += [
        user.get("email", ""),
        profile.get("phone", ""),
        "",
        "PROFIL",
        profile.get("about", ""),
        "",
        "FORMATION ET DIPLOMES",
        profile.get("education", ""),
        "",
        "COMPETENCES",
        ", ".join(profile.get("skills", [])),
        "",
        "EXPERIENCES",
    ]
    for exp in profile.get("professionalExperiences", []):
        lines += [
            exp.get("position", "") + " — " + exp.get("company", ""),
            " — ".join(
                filter(
                    None, [exp.get("commune"), exp.get("location"), exp.get("address")]
                )
            ),
            exp.get("period")
            or (exp.get("startDate", "") + " — " + (exp.get("endDate") or "En cours")),
            exp.get("description", ""),
            "",
        ]
    lines += [
        "DISPONIBILITE",
        profile.get("availableFrom", ""),
        "Contrats : " + ", ".join(profile.get("contracts", [])),
        "",
        "Généré le "
        + date.today().isoformat()
        + ". Informations déclarées par le candidat.",
    ]
    rendered = []
    for line in lines:
        for paragraph in str(line).splitlines() or [""]:
            rendered.extend(textwrap.wrap(paragraph, width=85) or [""])
    pages = [rendered[i : i + 48] for i in range(0, len(rendered), 48)] or [[]]
    objects = []

    def add(data):
        objects.append(data)
        return len(objects)

    add(b"<< /Type /Catalog /Pages 2 0 R >>")
    add(b"")
    font = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    ids = []
    for page in pages:
        content = (
            b"q 0.02 0.43 0.65 rg 0 756 595 70 re f Q\n" if premium else b""
        ) + b"BT /F1 11 Tf 14 TL 42 790 Td\n"
        for index, line in enumerate(page):
            content += b"1 1 1 rg\n" if premium and index < 3 else b"0 0 0 rg\n"
            encoded = (
                line.encode("cp1252", "replace")
                .replace(b"\\", b"\\\\")
                .replace(b"(", b"\\(")
                .replace(b")", b"\\)")
            )
            content += b"(" + encoded + b") Tj T*\n"
        content += b"ET"
        stream = add(
            b"<< /Length "
            + str(len(content)).encode()
            + b" >>\nstream\n"
            + content
            + b"\nendstream"
        )
        ids.append(
            add(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 {font} 0 R >> >> /Contents {stream} 0 R >>".encode()
            )
        )
    objects[1] = (
        "<< /Type /Pages /Count "
        + str(len(ids))
        + " /Kids ["
        + " ".join(str(i) + " 0 R" for i in ids)
        + "] >>"
    ).encode()
    pdf = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += str(i).encode() + b" 0 obj\n" + obj + b"\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets[1:]:
        pdf += f"{offset:010d} 00000 n \n".encode()
    pdf += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return pdf
