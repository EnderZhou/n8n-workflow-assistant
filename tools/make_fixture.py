"""Regenerate the offline fixture with XlsxWriter 3.3.7. No device data is read."""
from datetime import datetime
from pathlib import Path
import xlsxwriter

path = Path(__file__).resolve().parents[1] / 'skill/n8n-workflow-assistant/assets/multisheet-example.xlsx'
with xlsxwriter.Workbook(path, {'strings_to_urls': False, 'strings_to_formulas': False}) as book:
    book.set_properties({'author': 'Synthetic regression fixture', 'created': datetime(2026, 12, 30)})
    for name, keys in [('明细', [1, 2, 3]), ('副本', [2]), ('空表', [])]:
        sheet = book.add_worksheet(name)
        if keys:
            sheet.write_row(0, 0, ['设备名称', '序列号', 'MAC'])
        for row, key in enumerate(keys, 1):
            sheet.write_row(row, 0, [f'DEMO-{key}', f'02:FA:CE:00:11:{key:02X}', f'02:FA:CE:00:22:{key:02X}'])
            if key == 3:
                sheet.set_row(row, None, None, {'hidden': True})
