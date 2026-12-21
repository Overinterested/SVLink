"""Publication-oriented figures for SVLINK reports.

The preferred renderer uses scienceplots and seaborn.  A small SVG fallback is
kept in the same module so a minimal server Python installation still produces
downloadable figures rather than an empty report section.
"""
import html
from pathlib import Path
from collections import OrderedDict

try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import seaborn as sns
    import scienceplots  # noqa: F401: registers the science style
    HAS_SCIENCE_STACK = True
except ImportError:
    matplotlib = plt = sns = None
    HAS_SCIENCE_STACK = False


def _save(fig, path):
    fig.savefig(path, dpi=220, bbox_inches='tight', facecolor='white')
    plt.close(fig)


def build_figures(payload, assets):
    assets.mkdir(parents=True, exist_ok=True)
    if not HAS_SCIENCE_STACK:
        return _build_svg_fallback(payload, assets)
    overview = payload.get('overview', {})
    sns.set_theme(style='whitegrid', context='notebook', palette=['#a9d8c4', '#efb4bd', '#aecfe5', '#cec1e2', '#f2d39f'])
    figures = {}
    with plt.style.context(['science', 'no-latex']):
        figures['sv_type_distribution'] = _bar(overview.get('svTypeCounts', {}), 'Structural variant type', 'Number of SVs', assets / 'sv_type_distribution.png', horizontal=False)
        figures['contig_distribution'] = _bar(overview.get('chromosomeCounts', {}), 'Contig distribution', 'Number of SVs', assets / 'contig_distribution.png', horizontal=True)
        figures['length_distribution'] = _bar(overview.get('lengthBins', {}), 'SV length distribution', 'Number of SVs', assets / 'length_distribution.png', horizontal=False)
        figures['allele_frequency'] = _bar(overview.get('alleleFrequencyBins', {}), 'Allele-frequency availability', 'Number of SVs', assets / 'allele_frequency.png', horizontal=False)
        groups = OrderedDict((key, 0) for key in ('0', '1', '2-5', '6-20', '21-100', '101-200', '201+', 'Unavailable'))
        for key, count in overview.get('carrierBins', {}).items():
            try:
                value = int(key)
                bucket = '0' if value == 0 else '1' if value == 1 else '2-5' if value <= 5 else '6-20' if value <= 20 else '21-100' if value <= 100 else '101-200' if value <= 200 else '201+'
            except ValueError:
                bucket = 'Unavailable'
            groups[bucket] += count
        figures['carrier_count'] = _bar(groups, 'Carrier count per SV (all records)', 'Number of SVs', assets / 'carrier_count.png', horizontal=False)
        figures['filter_status'] = _bar(overview.get('filterCounts', {}), 'Caller FILTER states', 'Number of SVs', assets / 'filter_status.png', horizontal=False)
    return figures


MACARON = ['#a9d8c4', '#efb4bd', '#aecfe5', '#cec1e2', '#f2d39f', '#c5d6a6']


def _build_svg_fallback(payload, assets):
    """Render compact dependency-free SVGs when the optional plot stack is absent."""
    overview = payload.get('overview', {})
    values = [
        ('sv_type_distribution', overview.get('svTypeCounts', {}), 'Structural variant type', False),
        ('contig_distribution', overview.get('chromosomeCounts', {}), 'Contig distribution', True),
        ('length_distribution', overview.get('lengthBins', {}), 'SV length distribution', False),
        ('allele_frequency', overview.get('alleleFrequencyBins', {}), 'Allele-frequency availability', False),
        ('filter_status', overview.get('filterCounts', {}), 'Caller FILTER states', False),
    ]
    groups = OrderedDict((key, 0) for key in ('0', '1', '2-5', '6-20', '21-100', '101-200', '201+', 'Unavailable'))
    for key, count in overview.get('carrierBins', {}).items():
        try:
            value = int(key)
            bucket = '0' if value == 0 else '1' if value == 1 else '2-5' if value <= 5 else '6-20' if value <= 20 else '21-100' if value <= 100 else '101-200' if value <= 200 else '201+'
        except (TypeError, ValueError):
            bucket = 'Unavailable'
        groups[bucket] += int(count)
    values.append(('carrier_count', groups, 'Carrier count per SV (all records)', False))
    figures = {}
    for name, data, title, horizontal in values:
        path = assets / (name + '.svg')
        _fallback_bar(data, title, path, horizontal=horizontal)
        figures[name] = path.name
    return figures


def _fallback_bar(values, title, path, horizontal=False):
    entries = [(str(key), int(value)) for key, value in values.items()]
    if len(entries) > 24:
        entries = sorted(entries, key=lambda item: item[1], reverse=True)[:23] + [('Other', sum(item[1] for item in entries[23:]))]
    width, row_height, left = 760, 28, 175
    height = 70 + max(1, len(entries)) * row_height
    maximum = max(1, max([item[1] for item in entries] or [0]))
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(title)}">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<text x="16" y="28" font-family="Arial,sans-serif" font-size="16" font-weight="700">{html.escape(title)}</text>']
    for index, (label, number) in enumerate(entries):
        y = 48 + index * row_height
        color = MACARON[index % len(MACARON)]
        if horizontal:
            bar_width = max(1, round((width - left - 45) * number / maximum))
            parts.append(f'<text x="16" y="{y + 16}" font-family="Arial,sans-serif" font-size="12">{html.escape(label)}</text>')
            parts.append(f'<rect x="{left}" y="{y + 3}" width="{bar_width}" height="16" rx="3" fill="{color}"/>')
            parts.append(f'<text x="{left + bar_width + 8}" y="{y + 16}" font-family="Arial,sans-serif" font-size="12">{number:,}</text>')
        else:
            bar_height = max(1, round((height - 70) * number / maximum))
            x = left + index * max(1, (width - left - 35) // max(1, len(entries)))
            bar_y = height - 28 - bar_height
            parts.append(f'<rect x="{x}" y="{bar_y}" width="24" height="{bar_height}" rx="3" fill="{color}"><title>{html.escape(label)}: {number:,}</title></rect>')
            parts.append(f'<text x="{x + 12}" y="{height - 10}" text-anchor="middle" font-family="Arial,sans-serif" font-size="10">{html.escape(label)}</text>')
    parts.append('</svg>')
    path.write_text(''.join(parts), encoding='utf-8')


def _bar(values, title, ylabel, path, horizontal=False, limit=None):
    entries = [(str(k), int(v)) for k, v in values.items()]
    if limit:
        entries = entries[:limit]
    labels = [item[0] for item in entries]
    numbers = [item[1] for item in entries]
    fig, ax = plt.subplots(figsize=(6.4, 3.7))
    colors = sns.color_palette(['#a9d8c4', '#efb4bd', '#aecfe5', '#cec1e2', '#f2d39f'], max(1, len(entries)))
    if horizontal:
        labels = labels[::-1]
        numbers = numbers[::-1]
        ax.barh(labels, numbers, color=colors[:len(labels)])
        ax.set_xlabel(ylabel)
        ax.set_ylabel('Contig')
    else:
        ax.bar(labels, numbers, color=colors[:len(labels)])
        ax.set_ylabel(ylabel)
        ax.tick_params(axis='x', rotation=35)
    ax.set_title(title, loc='left', pad=10, weight='bold')
    ax.spines[['top', 'right']].set_visible(False)
    ax.grid(axis='y' if not horizontal else 'x', alpha=.25)
    fig.tight_layout()
    _save(fig, path)
    return path.name
