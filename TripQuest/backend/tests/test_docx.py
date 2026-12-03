from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
import pytest
from fastapi.testclient import TestClient
from app import main

NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'


def docx_bytes(body, numbering=None):
    output = BytesIO()
    with ZipFile(output, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr('word/document.xml', f'<w:document xmlns:w="{NS}"><w:body>{body}</w:body></w:document>')
        if numbering is not None:
            archive.writestr('word/numbering.xml', f'<w:numbering xmlns:w="{NS}">{numbering}</w:numbering>')
    return output.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'docx.sqlite3')
    monkeypatch.setattr(main.chat, 'settings', lambda: {'LLM_API_KEY': '', 'LLM_BASE_URL': '', 'LLM_MODEL': ''})
    with TestClient(main.app) as client:
        yield client


def test_docx_body_table_numbering_and_trip(client):
    number = '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
    body = '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>成都一日游</w:t></w:r></w:p>'
    body += '<w:p><w:r><w:t>城市：成都</w:t></w:r></w:p>'
    body += f'<w:p>{number}<w:r><w:t>人民</w:t></w:r><w:hyperlink><w:r><w:t>公园：喝茶</w:t></w:r></w:hyperlink></w:p>'
    body += f'<w:tbl><w:tr><w:tc><w:p>{number}<w:r><w:t>太古里：看街景</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
    body += '<w:p><w:r><w:t>最后留点时间休息。</w:t></w:r></w:p>'
    numbering = '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
    response = client.post('/api/v1/documents', files={'file': ('攻略.DOCX', docx_bytes(body, numbering))})
    assert response.status_code == 200
    trip = client.post('/api/v1/trips', json={'document_id': response.json()['document_id']}).json()
    assert trip['title'] == '成都一日游'
    assert trip['city'] == '成都'
    assert [s['name'] for s in trip['stops']] == ['人民公园', '太古里']
    assert trip['stops'][0]['tasks'][0]['description'] == '喝茶'
    assert trip['content'] == '# 成都一日游\n城市：成都\n1. 人民公园：喝茶\n2. 太古里：看街景\n最后留点时间休息。'
    assert all(not s['confirmed'] for s in trip['stops'])


def test_docx_list_styles(client):
    body = ''.join(f'<w:p><w:pPr><w:pStyle w:val="ListNumber"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>' for text in ['西湖：散步', '曲院风荷：休息'])
    doc = client.post('/api/v1/documents', files={'file': ('list.docx', docx_bytes(body))}).json()
    trip = client.post('/api/v1/trips', json={'document_id': doc['document_id']}).json()
    assert [s['name'] for s in trip['stops']] == ['西湖', '曲院风荷']


@pytest.mark.parametrize('filename,data,status', [
    ('empty.docx', docx_bytes('<w:p/>'), 422),
    ('fake.docx', b'not a word document', 422),
    ('broken.docx', docx_bytes('<w:p>'), 422),
    ('old.doc', b'legacy word', 422),
    ('long.docx', docx_bytes('<w:p><w:r><w:t>' + '旅' * 30001 + '</w:t></w:r></w:p>'), 413),
    ('expanded.docx', docx_bytes('<w:p><w:r><w:t>' + 'x' * (5 * 1024 * 1024) + '</w:t></w:r></w:p>'), 413),
])
def test_docx_invalid_inputs(client, filename, data, status):
    response = client.post('/api/v1/documents', files={'file': (filename, data)})
    assert response.status_code == status
    assert 'message' in response.json()['error']
