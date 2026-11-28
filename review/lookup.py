from html import escape

from review.book import read_book
from workshop_data import Problem, positive_integer
from workshop_http import link


def lookup_book(db, number):
    number = positive_integer(number, 'book')
    book = read_book(db, number)
    if book is None:
        raise Problem(404, 'book_missing', '没有此讲评册')
    return book


def render_book(book):
    release = book['release']
    cells = ', '.join(str(cell) for cell in release['targets'])
    switchable = book.get('changeover') is not None
    items = []
    for stroke in book['strokes']:
        line = (f'<li>第 {stroke["sequence"]} 笔 · 格 {stroke["cell"]} · 刷具 {escape(stroke["brush"])} · '
                + link('/receipt', stroke['operation'], session=stroke['session'], operation=stroke['operation']) + '</li>')
        if switchable:
            glaze_label = '蓝釉' if stroke.get('glaze') == 'blue' else '红釉'
            cleaning = stroke.get('cleaning')
            cleaning_text = '未清洗（红笔）' if cleaning is None else f'清洗任次 {cleaning}'
            line = (f'<li>第 {stroke["sequence"]} 笔 · 格 {stroke["cell"]} · 刷具 {escape(stroke["brush"])} · '
                    f'{glaze_label} · {cleaning_text} · '
                    + link('/receipt', stroke['operation'], session=stroke['session'], operation=stroke['operation']) + '</li>')
        items.append(line)
    strokes = ''.join(items)
    heading = (f'<section><h2>讲评册 {book["book"]}</h2><p>场次 {escape(book["session"])} · '
               f'修订 {escape(release["revision"])} · {escape(release["glaze_label"])}</p>'
               f'<p>目标格 {cells} · 覆盖 {book["coverage"]} 格</p>')
    if switchable:
        changeover = book['changeover']
        heading += (f'<p>同场换色 · 操作号 {escape(changeover["operation"])} · 清洗任次 {changeover["cleaning"]} · '
                    f'蓝釉领用 {changeover["blue_issue"]} · 待核已清</p>')
    return heading + f'<p>{escape(book["notes"])}</p><h3>实际试涂</h3><ol>{strokes}</ol></section>'
