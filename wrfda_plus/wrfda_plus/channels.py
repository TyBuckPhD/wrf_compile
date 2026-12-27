"""Native ASCII channel routing from the offline coupling benchmark."""


def accepted(work):
    lines = (work / "gts_omb_oma_01").read_text().splitlines()
    if not lines or lines[0].split()[0] != "synop":
        return {}  # TEMP-only solve. The caller reconciles against the Jo counts.
    _, n = lines[0].split()
    result = {}
    for row in lines[2 : 2 * int(n) + 1 : 2]:
        fields = row.split()
        if not (len(fields) == 30):
            raise ValueError("Invalid or inconsistent WRFDA SYNOP diagnostics")
        for name, j in zip("uvtpq", range(5, 30, 5)):
            if int(fields[j + 2]) >= 0:
                index = fields[1][-5:], name
                if not (index not in result):
                    raise ValueError("Invalid or inconsistent WRFDA SYNOP diagnostics")
                result[index] = (float(fields[j]), float(fields[j + 1]), float(fields[j + 4]))
    return result


def mask(source, dest, sites, domain):
    rows = source.read_text().splitlines(keepends=True)
    if "EACH_FMT = (3(F12.3,I4,F7.2),11X,3(F12.3,I4,F7.2),11X,3(F12.3,I4,F7.2))\n" not in rows:
        raise ValueError("Invalid or inconsistent WRFDA channel mask")
    done = set()
    for i, header in enumerate(rows):
        if not header.startswith("FM-12 SYNOP"):
            continue
        site = header.split()[-1]
        if site not in sites:
            continue
        if not (site not in done):
            raise ValueError("Invalid or inconsistent WRFDA channel mask")
        done.add(site)
        row = rows[i + 2]
        if not (float(row[:12]) > 0 and int(row[12:16]) >= 0):
            raise ValueError("Invalid or inconsistent WRFDA channel mask")
        # Preserve station height (index 3) and its QC on both grids.
        for k in (1, 2, 4, 5, 6) if domain == 1 else (0,):
            offset = k * 23 + (k // 3) * 11 + 12
            if not (int(row[offset : offset + 4]) == int(row.split()[3 * k + 1])):
                raise ValueError("Invalid or inconsistent WRFDA channel mask")
            if domain == 1:
                # A negative QC flag alone can be superseded by surface correction.
                row = row[: offset - 12] + f"{-888888.0:12.3f}" + row[offset:]
            row = row[:offset] + f"{-88:4d}" + row[offset + 4 :]
        rows[i + 2] = row
    if not (sites == done):
        raise ValueError("Invalid or inconsistent WRFDA channel mask")
    with dest.open("x") as f:
        f.writelines(rows)
