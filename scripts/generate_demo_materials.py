from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "examples" / "C-001" / "demo_materials"
VARIANTS = ROOT / "examples" / "C-001" / "test_variants"
FONT_PATH = Path("C:/Windows/Fonts/simsun.ttc")
FONT_NAME = "DemoChinese"
COMPANY = "杭州启衡精密机械有限公司"
USCC = "913301126Q53GTH6BJ"


def draw_header(pdf: canvas.Canvas, title: str) -> float:
    width, height = A4
    pdf.setFillColor(HexColor("#17365D"))
    pdf.rect(0, height - 104, width, 104, fill=1, stroke=0)
    pdf.setFillColorRGB(1, 1, 1)
    pdf.setFont(FONT_NAME, 22)
    pdf.drawString(52, height - 62, title)
    pdf.setFont(FONT_NAME, 10)
    pdf.drawString(52, height - 84, "企业客户资料核验演示文件")
    pdf.setFillColor(HexColor("#A33A32"))
    pdf.setFont(FONT_NAME, 9)
    pdf.drawRightString(width - 52, height - 84, "合成演示材料 · 非真实客户文件")
    return height - 135


def draw_fields(pdf: canvas.Canvas, y: float, fields: list[tuple[str, str]]) -> float:
    for label, value in fields:
        pdf.setFillColor(HexColor("#172333"))
        pdf.setFont(FONT_NAME, 11)
        pdf.drawString(60, y, f"{label}：{value}")
        pdf.setStrokeColor(HexColor("#D9E1E8"))
        pdf.line(60, y - 8, 535, y - 8)
        y -= 31
    return y


def draw_footer(pdf: canvas.Canvas, page: int) -> None:
    width, _ = A4
    pdf.setFillColor(HexColor("#7B8796"))
    pdf.setFont(FONT_NAME, 8)
    pdf.drawString(52, 28, "本文件仅用于 FTEC5660 项目演示，不构成真实证照或银行档案。")
    pdf.drawRightString(width - 52, 28, f"第 {page} 页")


def create_document(
    filename: str,
    title: str,
    pages: list[list[tuple[str, str]]],
    output_dir: Path = OUTPUT,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(output_dir / filename), pagesize=A4)
    for page_number, fields in enumerate(pages, start=1):
        y = draw_header(pdf, title)
        draw_fields(pdf, y, fields)
        draw_footer(pdf, page_number)
        if page_number < len(pages):
            pdf.showPage()
    pdf.save()


def main() -> None:
    pdfmetrics.registerFont(TTFont(FONT_NAME, str(FONT_PATH), subfontIndex=0))
    create_document(
        "杭州启衡精密机械有限公司_营业执照_20261121.pdf",
        "营业执照",
        [[
            ("企业名称", COMPANY),
            ("统一社会信用代码", USCC),
            ("注册地址", "杭州市临安区青山路19号"),
            ("法定代表人", "徐敏"),
            ("成立日期", "2018-06-12"),
            ("经营范围", "机械零部件加工、销售及技术服务"),
            ("注册资本", "500万元人民币"),
            ("所属行业", "通用设备制造业"),
            ("材料日期", "2026-11-21"),
        ]],
    )
    create_document(
        "杭州启衡精密机械有限公司_经营场所证明_20261121.pdf",
        "经营场所使用证明",
        [[
            ("企业名称", COMPANY),
            ("经营地址", "杭州市临安区科技大道61号"),
            ("联系人", "周然"),
            ("联系电话", "13700000001"),
            ("材料日期", "2026-11-21"),
            ("有效期至", "2028-05-26"),
        ]],
    )
    create_document(
        "企业客户资料变更申请书_杭州启衡_20261121.pdf",
        "企业客户资料变更申请书",
        [
            [
                ("企业名称", COMPANY),
                ("统一社会信用代码", USCC),
                ("经营地址", "杭州市临安区科技大道61号"),
                ("联系人", "周然"),
                ("联系电话", "13700000001"),
                ("开户行", "中国工商银行苏州工业园区支行"),
                ("账号", "12020211099000001"),
                ("材料日期", "2026-11-21"),
            ],
            [
                ("营业收入", "1280"),
                ("统计期间", "2025年度"),
                ("币种", "CNY"),
                ("金额单位", "万元"),
            ],
        ],
    )
    create_document(
        "法定代表人授权委托书_杭州启衡_20261121.pdf",
        "法定代表人授权委托书",
        [[
            ("企业名称", COMPANY),
            ("统一社会信用代码", USCC),
            ("法定代表人", "徐敏"),
            ("证件号码", "33011219800921343X"),
            ("联系人", "周然"),
            ("联系电话", "13700000001"),
            ("材料日期", "2026-11-21"),
        ]],
    )
    create_document(
        "存量客户档案_杭州启衡_v7.pdf",
        "企业存量客户档案",
        [
            [
                ("企业名称", COMPANY),
                ("统一社会信用代码", USCC),
                ("注册地址", "杭州市临安区青山路19号"),
                ("经营地址", "杭州市临安区青山路19号"),
                ("法定代表人", "徐敏"),
                ("证件号码", "33011219800921343X"),
                ("联系人", "周然"),
                ("联系电话", "13700000001"),
                ("成立日期", "2018-06-12"),
                ("经营范围", "机械零部件加工、销售及技术服务"),
            ],
            [
                ("注册资本", "500万元人民币"),
                ("所属行业", "通用设备制造业"),
                ("营业收入", "1190"),
                ("统计期间", "2025年度"),
                ("币种", "CNY"),
                ("金额单位", "万元"),
                ("开户行", "中国工商银行苏州工业园区支行"),
                ("账号", "12020211099000001"),
                ("材料日期", "2026-08-01"),
                ("档案版本", "v7"),
            ],
        ],
    )
    create_document(
        "企业客户资料变更申请书_地址冲突测试.pdf",
        "企业客户资料变更申请书（测试变体）",
        [[
            ("企业名称", COMPANY),
            ("统一社会信用代码", USCC),
            ("经营地址", "杭州市临安区科技大道88号"),
            ("联系人", "周然"),
            ("联系电话", "13700000001"),
            ("开户行", "中国工商银行苏州工业园区支行"),
            ("账号", "12020211099000001"),
            ("材料日期", "2026-11-21"),
            ("营业收入", "1280"),
            ("统计期间", "2025年度"),
            ("币种", "CNY"),
            ("金额单位", "万元"),
        ]],
        output_dir=VARIANTS,
    )
    create_document(
        "经营场所证明_已过期测试.pdf",
        "经营场所使用证明（测试变体）",
        [[
            ("企业名称", COMPANY),
            ("经营地址", "杭州市临安区科技大道61号"),
            ("联系人", "周然"),
            ("联系电话", "13700000001"),
            ("材料日期", "2024-03-15"),
            ("有效期至", "2025-03-14"),
        ]],
        output_dir=VARIANTS,
    )
    create_document(
        "企业客户资料变更申请书_季度收入测试.pdf",
        "企业客户资料变更申请书（测试变体）",
        [
            [
                ("企业名称", COMPANY),
                ("统一社会信用代码", USCC),
                ("经营地址", "杭州市临安区科技大道61号"),
                ("联系人", "周然"),
                ("联系电话", "13700000001"),
                ("开户行", "中国工商银行苏州工业园区支行"),
                ("账号", "12020211099000001"),
                ("材料日期", "2026-11-21"),
            ],
            [
                ("营业收入", "320"),
                ("统计期间", "2026年第3季度"),
                ("币种", "CNY"),
                ("金额单位", "万元"),
            ],
        ],
        output_dir=VARIANTS,
    )


if __name__ == "__main__":
    main()
