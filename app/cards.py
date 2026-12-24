"""Feishu card primitives. Only simple account labels qualify for styled cells."""
import json
import re

# gateway.request uses the stdlib JSON defaults. Reserve space for the envelope and signature.
BUDGET = 19000


def size(value):
    return len(json.dumps(value))


def plain(text):
    return {"tag": "plain_text", "content": text}


def card(title, color, elements):
    return {"config": {"wide_screen_mode": True},
            "header": {"template": color, "title": plain(title)}, "elements": elements}


def block(value):
    return {"tag": "div", "text": plain(value)}


def fields(values):
    return {"tag": "div", "fields": [{"is_short": True, "text": plain(value)} for value in values]}


def section(elements, heading, *body):
    elements.extend([{"tag": "hr"}, {"tag": "div", "text": {
        "tag": "lark_md", "content": f"**{heading}**"}}, *body])


def table(headers, rows):
    columns = [dict(name=f"c{i}", display_name=h, data_type="text") for i, h in enumerate(headers)]
    return dict(tag="table", page_size=10, row_height="low", freeze_first_column=True,
                header_style=dict(background_style="grey", bold=True), columns=columns,
                rows=[{f"c{i}": cell for i, cell in enumerate(row)} for row in rows])


def style_account_column(table):
    names = [row["c0"] for row in table["rows"]]
    if not any("\n" in name for name in names):
        return
    table["row_height"] = "58px"
    table["columns"][0]["width"] = "130px"
    # A column has one shared data type. Use plain multiline cells for the
    # whole column when any label might be interpreted as Markdown.
    if not all(re.fullmatch(r"[\w +（）()·-]+(?:\n[\w +（）()·-]+)?", name) for name in names):
        return
    table["columns"][0]["data_type"] = "markdown"
    for row in table["rows"]:
        name, _, plan = row["c0"].partition("\n")
        if plan:
            row["c0"] = f"{name}\n<text_tag color='neutral'>{plan}</text_tag>"


def cell_text(column, value):
    if column["data_type"] == "markdown":
        return re.sub(r"\n<text_tag color='neutral'>([^<>]+)</text_tag>$", r"\n\1", value)
    return value


def as_text(value):
    lines = [value["header"]["title"]["content"]]
    for element in value["elements"]:
        if "text" in element:
            text = element["text"]
            lines.append(text["content"][2:-2] if text["tag"] == "lark_md" else text["content"])
        for field in element.get("fields", []):
            lines.append(field["text"]["content"].replace("\n", " "))
        if element["tag"] == "table":
            columns = element["columns"]
            lines.append(" · ".join(c["display_name"] for c in columns))
            for row in element["rows"]:
                lines.append(" · ".join(cell_text(c, row[c["name"]]) for c in columns))
    return "\n".join(lines)
