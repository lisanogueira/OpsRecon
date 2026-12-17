"""Relatório HTML e texto das notificações."""

from __future__ import annotations

from html import escape
from typing import Any

LABELS = {
    "MISSING_IN_CUSTODIAN": "Ausente no custodiante",
    "MISSING_IN_INTERNAL": "Ausente no interno",
    "DUPLICATED": "Duplicada",
    "TRADE_DATE_MISMATCH": "Data divergente",
    "ACCOUNT_ID_MISMATCH": "Conta divergente",
    "ASSET_MISMATCH": "Ativo divergente",
    "SIDE_MISMATCH": "Compra/venda divergente",
    "CURRENCY_MISMATCH": "Moeda divergente",
    "QUANTITY_MISMATCH": "Quantidade divergente",
    "PRICE_MISMATCH": "Preço divergente",
    "AMOUNT_MISMATCH": "Valor divergente",
}

_STYLE = """
body{font:16px/1.5 system-ui,sans-serif;color:#1c2430;max-width:860px;
margin:40px auto;padding:0 20px}
h1{font-size:1.6rem;margin-bottom:0}h2{font-size:1.1rem;margin-top:2rem}
p.meta{color:#5a6577;margin-top:4px}dl{display:flex;flex-wrap:wrap;gap:32px}
dt{color:#5a6577;font-size:.85rem}dd{margin:0;font-size:1.6rem;font-weight:600}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:8px;border-bottom:1px solid #dde2ea}
.num{text-align:right;font-variant-numeric:tabular-nums}.ai{background:#f3f6fb;padding:16px 20px}
.ai p{margin:0 0 .6em;white-space:pre-line}small{color:#5a6577}
"""


def label(break_type: str) -> str:
    return LABELS.get(break_type, break_type)


def money(value: str, currency: str) -> str:
    text = f"{float(value):,.2f}" if len(value) < 15 else value
    return f"{currency} " + text.translate(str.maketrans(",.", ".,"))


def percent(value: float) -> str:
    return f"{value:.2f}%".replace(".", ",")


def _table(headers: list[str], rows: list[list[str]], numeric: set[int]) -> str:
    def cells(tag: str, values: list[str]) -> str:
        return "".join(
            f"<{tag}{' class="num"' if i in numeric else ''}>{escape(v)}</{tag}>"
            for i, v in enumerate(values)
        )

    body = "".join(f"<tr>{cells('td', row)}</tr>" for row in rows)
    return f"<table><thead><tr>{cells('th', headers)}</tr></thead><tbody>{body}</tbody></table>"


def render_html(
    business_date: str, file_name: str, summary: dict[str, Any], ai_summary: str | None
) -> str:
    figures = [
        ("Operações", str(summary["total_operations"])),
        ("Conciliadas", str(summary["matched"])),
        ("Divergentes", str(summary["breaks"])),
        ("Taxa de conciliação", percent(summary["match_rate"])),
    ]
    parts = [
        '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f"<title>Conciliação {escape(business_date)}</title><style>{_STYLE}</style></head><body>",
        f"<h1>Conciliação de {escape(business_date)}</h1>",
        f'<p class="meta">Arquivo {escape(file_name)}</p><dl>',
        *[f"<div><dt>{escape(k)}</dt><dd>{escape(v)}</dd></div>" for k, v in figures],
        "</dl>",
    ]
    if ai_summary:
        parts.append(
            f'<h2>Resumo</h2><div class="ai"><p>{escape(ai_summary)}</p>'
            "<small>Texto gerado por IA. Os números oficiais são os das tabelas.</small></div>"
        )
    if summary["breaks"]:
        types = [[label(k), str(v)] for k, v in summary["breaks_by_type"].items()]
        impact = [[money(v, k)] for k, v in summary["impact_by_currency"].items()]
        top = [
            [
                b["operation_id"],
                ", ".join(label(t) for t in b["break_types"]),
                money(b["impact"], b["currency"]),
            ]
            for b in summary["top_breaks"]
        ]
        parts += [
            "<h2>Divergências por tipo</h2>",
            _table(["Tipo", "Ocorrências"], types, {1}),
            "<h2>Impacto por moeda</h2>",
            _table(["Diferença total"], impact, set()),
            f"<h2>{len(top)} maiores divergências</h2>",
            _table(["Operação", "Divergência", "Impacto"], top, {2}),
        ]
    else:
        parts.append("<p>Nenhuma divergência encontrada.</p>")
    return "".join([*parts, "</body></html>"])


def render_message(
    event: dict[str, Any], summary: dict[str, Any], url: str, ttl_minutes: int
) -> tuple[str, str]:
    """Assunto e corpo do e-mail de sucesso. O SNS só aceita ASCII no assunto."""
    subject = f"[OpsRecon] {event['business_date']}: {summary['breaks']} divergencias"
    lines = [
        f"Conciliação de {event['business_date']} concluída ({event['file_name']}).",
        "",
        f"Operações: {summary['total_operations']}",
        f"Conciliadas: {summary['matched']} ({percent(summary['match_rate'])})",
        f"Divergentes: {summary['breaks']}",
        *[f"  {label(k)}: {v}" for k, v in summary["breaks_by_type"].items()],
    ]
    if summary["impact_by_currency"]:
        impact = ", ".join(money(v, k) for k, v in summary["impact_by_currency"].items())
        lines.append(f"Impacto: {impact}")
    if event.get("ai_summary"):
        lines += ["", "Resumo gerado por IA:", event["ai_summary"]]
    lines += ["", f"Relatório (o link expira em até {ttl_minutes} min):", url]
    return subject, "\n".join(lines)


def render_quarantine_message(event: dict[str, Any]) -> tuple[str, str]:
    errors = event["errors"]
    body = [
        "Um arquivo foi recusado na validação e não foi conciliado.",
        "",
        f"Origem: {event['key']}",
        f"Quarentena: {event['quarantine_key']}",
        "",
        "Problemas encontrados:",
        *[f"  {e}" for e in errors],
        "",
        f"Lista completa: {event['quarantine_key']}.errors.json",
        "Corrija o arquivo na origem e envie de novo para a pasta incoming/.",
    ]
    return "[OpsRecon] Arquivo em quarentena", "\n".join(body)
