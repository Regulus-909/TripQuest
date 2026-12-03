"""Extract DOCX text in document order without opening Word or executing content."""
from io import BytesIO
from zipfile import ZipFile
import xml.etree.ElementTree as ET

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


class ExpandedDocumentTooLarge(ValueError):
    pass


def extract_docx(data: bytes) -> str:
    with ZipFile(BytesIO(data)) as archive:
        def read_xml(name, limit):
            info = archive.getinfo(name)
            if info.file_size > limit:
                raise ExpandedDocumentTooLarge()
            raw = archive.read(name)
            if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
                raise ValueError('Unsupported XML declaration')
            return ET.fromstring(raw)

        root = read_xml('word/document.xml', 5 * 1024 * 1024)
        body = root.find(W + 'body')
        if root.tag != W + 'document' or body is None:
            raise ValueError('Missing document body')
        starts, counters = {}, {}
        if 'word/numbering.xml' in archive.namelist():
            numbering = read_xml('word/numbering.xml', 1024 * 1024)
            abstract = {}
            for item in numbering.findall(W + 'abstractNum'):
                levels = {}
                for level in item.findall(W + 'lvl'):
                    start, fmt = level.find(W + 'start'), level.find(W + 'numFmt')
                    levels[level.get(W + 'ilvl', '0')] = (
                        int(start.get(W + 'val', '1')) if start is not None else 1,
                        fmt.get(W + 'val', 'decimal') if fmt is not None else 'decimal',
                    )
                abstract[item.get(W + 'abstractNumId')] = levels
            for num in numbering.findall(W + 'num'):
                ref = num.find(W + 'abstractNumId')
                levels = dict(abstract.get(ref.get(W + 'val'), {})) if ref is not None else {}
                for override in num.findall(W + 'lvlOverride'):
                    start = override.find(W + 'startOverride')
                    if start is not None:
                        level = override.get(W + 'ilvl', '0')
                        levels[level] = (int(start.get(W + 'val', '1')), levels.get(level, (1, 'decimal'))[1])
                starts[num.get(W + 'numId')] = levels

        def paragraph_text(paragraph):
            parts = []
            def visit(node):
                if node is not paragraph and node.tag == W + 'p':
                    return  # Nested text boxes are extracted by their own paragraph.
                if node.tag == W + 't':
                    parts.append(node.text or '')
                elif node.tag == W + 'tab':
                    parts.append('\t')
                elif node.tag in {W + 'br', W + 'cr'}:
                    parts.append('\n')
                for child in node:
                    visit(child)
            visit(paragraph)
            return ''.join(parts).strip()

        lines = []
        # Paragraphs in table cells and text boxes participate in body order.
        for paragraph in body.iter(W + 'p'):
            text = paragraph_text(paragraph)
            if not text:
                continue
            props = paragraph.find(W + 'pPr')
            num = props.find(W + 'numPr') if props is not None else None
            style = props.find(W + 'pStyle') if props is not None else None
            style_name = style.get(W + 'val', '') if style is not None else ''
            if num is not None:
                num_id, level = num.find(W + 'numId'), num.find(W + 'ilvl')
                if num_id is not None and num_id.get(W + 'val') != '0':
                    num_id = num_id.get(W + 'val')
                    level = level.get(W + 'val', '0') if level is not None else '0'
                    start, fmt = starts.get(num_id, {}).get(level, (1, 'decimal'))
                    key = (num_id, level)
                    counters[key] = counters.get(key, start - 1) + 1
                    for other in list(counters):
                        if other[0] == num_id and int(other[1]) > int(level):
                            del counters[other]
                    text = ('- ' if fmt == 'bullet' else f'{counters[key]}. ') + text
            elif style_name.lower().startswith('listnumber'):
                key = ('style', style_name)
                counters[key] = counters.get(key, 0) + 1
                text = f'{counters[key]}. ' + text
            elif style_name.lower().startswith('listbullet'):
                text = '- ' + text
            elif style_name.lower() in {'title', 'heading1'}:
                text = '# ' + text
            lines.append(text)
        return '\n'.join(lines)
