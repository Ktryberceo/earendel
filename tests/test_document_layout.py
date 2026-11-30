"""Regression cases from the alpha document trial, read with the shipped libraries."""
import importlib.util
import io
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import write_file_tool as writer

LETTER = """# Application — Data Analyst

Acme Analytics
20121 Milan, Italy

## Experience
- Analysed reporting data.
- Built monthly budgets.

| Project and outcome | Year |
|---|---|
| Annual operating budget and quarterly review | 2026 |
"""
BUDGET = """# Budget
| Category | Amount (EUR) | Discount (%) | Date |
|---|---|---|---|
| Training | 275 | 0.25 | 2026-11-30 |
| Materials | 125 | 0.10 | 2026-12-01 |
| Total | =SUM(B2:B3) | | |
"""
SLIDES = """# Bean & Bloom
Neighbourhood coffee in Milan
## Opening hours
- Monday through Friday, 08:00–17:00
- Sunday, 09:00–14:00
Notes: Mention the holiday schedule.
"""# What the model passed to write_file in acceptance case 13 (2026-11-30), cover and contact trimmed.
CAFE_DECK = """# Cornerstone Coffee

A new coffee shop in the heart of town — warm, welcoming, and built for slow mornings and good conversations.

---

# Menu

**Espresso & Coffee**
- Espresso
- Cappuccino
- Flat White
- Latte
- Americano
- Espresso Macchiato

**Breakfast**
- Avocado Toast with poached egg
- Granola bowl with yogurt & berries
- Smoked salmon open sandwich

**Pastries & Bakes**
- Butter Croissant
- Chocolate muffin
- Almond slice
- Seasonal cake of the day

**Hot Drinks**
- Chai latte
- Honey & ginger tea
- Hot chocolate

**Notes:** All menu items are made in-house daily. Decaf and plant-based milks available on request.

---

# Prices

| Item | Price |
|---|---|
| Espresso | €2.50 |
| Cappuccino | €3.50 |
| Flat White | €3.80 |
| Latte | €3.90 |
| Americano | €3.20 |
| Espresso Macchiato | €3.00 |
| Chai Latte | €4.20 |
| Hot Chocolate | €4.00 |
| Avocado Toast | €7.50 |
| Granola Bowl | €6.50 |
| Smoked Salmon Sandwich | €8.50 |
| Butter Croissant | €3.20 |
| Chocolate Muffin | €3.50 |
| Almond Slice | €3.00 |
| Seasonal Cake of the Day | €4.50 |

All prices include VAT. 10% discount for orders placed via the app.

---

# Opening Hours

| Day | Hours |
|---|---|
| Monday | 7:30 – 18:00 |
| Tuesday | 7:30 – 18:00 |
| Wednesday | 7:30 – 18:00 |
| Thursday | 7:30 – 18:00 |
| Friday | 7:30 – 19:00 |
| Saturday | 8:00 – 19:00 |
| Sunday | 8:30 – 17:00 |

**Notes:**
- Doors open 30 minutes before service.
- Holiday hours may vary — check our social pages for updates.

---

# Contact

123 Meridian Street, Old Town
**Phone:** +1 (555) 123-4567
**Email:** hello@cornerstonecoffee.com
"""
# What the model passed to write_file in acceptance run 392c9174e1ad, case 13 (2026-11-30), trimmed: one # per
# slide, a ## (and a ###) under it; each heading became a slide, eight in all.
HEADED_DECK = """# Brew & Bloom
## A New Coffee Shop
### Your neighborhood spot for coffee, pastry and slow mornings

Notes: Welcoming first slide — warm, inviting tone.

---

# Our Menu
## Small plates and big-coffee favorites

- Espresso, cappuccino and flat white
- Pour-over and drip coffee
- Breakfast: croissant, toast, yogurt bowl

Notes: Simple, welcoming menu list.

---

# Prices
| Item | Price (€) |
| --- | --- |
| Espresso | 2.50 |
| Cappuccino / Flat White | 4.50 |
| Croissant | 3.20 |

---

# Opening Hours
| Day | Hours |
| --- | --- |
| Monday – Friday | 7:30 – 19:00 |
| Sunday | 9:00 – 18:00 |

---

# Contact
## Come find us

- Address: 12 Caffè Lane, City Center
- Phone: +39 000 000 0000

Notes: Invitation to visit and try the coffee.
"""


def sample(name, source):
    data = writer.prepare(name, source)[1]
    with ZipFile(io.BytesIO(data)) as package:
        for path in package.namelist():
            if path.endswith(('.xml', '.rels')):
                ET.fromstring(package.read(path))
    return io.BytesIO(data)


class LayoutTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('docx'), 'requires the shipped Word reader')
    def test_word_title_metadata_column_grid_and_page_field(self):
        from docx import Document
        doc = Document(sample('application.docx', LETTER))
        self.assertEqual(doc.core_properties.title, 'Application — Data Analyst')
        self.assertEqual(doc.core_properties.author, '')
        self.assertEqual(doc.paragraphs[0].style.name, 'Heading 1')
        self.assertIn('w:pBdr', doc.paragraphs[0]._p.xml)
        self.assertGreater(doc.tables[0].columns[0].width, doc.tables[0].columns[1].width)
        self.assertAlmostEqual(doc.sections[0].page_width.mm, 210, places=0)
        self.assertIn(' PAGE ', doc.sections[0].footer._element.xml)

    @unittest.skipUnless(importlib.util.find_spec('docx'), 'requires the shipped Word reader')
    def test_plain_letter_uses_filename_for_the_title_block(self):
        from docx import Document
        doc = Document(sample('Cover letter.docx', 'Dear team,\nPlease find my application enclosed.'))
        self.assertEqual(doc.paragraphs[0].text, 'Cover letter')
        self.assertEqual(doc.core_properties.title, 'Cover letter')
        self.assertIn('Dear team,', doc.paragraphs[1].text)

    @unittest.skipUnless(importlib.util.find_spec('openpyxl'), 'requires the shipped Excel reader')
    def test_excel_fills_print_and_header_units(self):
        import openpyxl
        book = openpyxl.load_workbook(sample('budget.xlsx', BUDGET))
        sheet = book.active
        for address in ('A1', 'D1', 'A4', 'D4'):
            self.assertEqual(sheet[address].fill.patternType, 'solid')
            self.assertTrue(sheet[address].font.bold)
        self.assertEqual(sheet.freeze_panes, 'A2')
        self.assertTrue(sheet.sheet_properties.pageSetUpPr.fitToPage)
        self.assertEqual((sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight), (1, 0))
        self.assertIn('€', sheet['B2'].number_format)
        self.assertIn('%', sheet['C2'].number_format)
        self.assertEqual(sheet['D2'].value.year, 2026)
        self.assertEqual(sheet['B4'].value, '=SUM(B2:B3)')
        self.assertIn('€', sheet['B4'].number_format)

    @unittest.skipUnless(importlib.util.find_spec('openpyxl'), 'requires the shipped Excel reader')
    def test_whole_percentage_points_in_one_column_remain_usable_in_formulas(self):
        import openpyxl
        data = sample('discounts.xlsx', 'Discount (%),Price,Discounted\n25,80,=B2*(1-A2/100)\n1,80,=B3*(1-A3/100)')
        sheet = openpyxl.load_workbook(data, data_only=True).active
        self.assertEqual((sheet['A2'].value, sheet['C2'].value), (25, 60))
        self.assertEqual((sheet['A3'].value, sheet['C3'].value), (1, 79.2))
        self.assertEqual(sheet['A2'].number_format, '0.00"%"')
        self.assertEqual(sheet['A3'].number_format, '0.00"%"')

    @unittest.skipUnless(importlib.util.find_spec('pptx'), 'requires the shipped PowerPoint reader')
    def test_tester_cover_tagline_and_ten_short_price_rows_fit_two_slides(self):
        from pptx import Presentation
        lines = ['# Café', '## Coffee and conversation', '---', '# Prices',
                 '| Item | Price |', '|---|---|'] + [f'| Item {i} | €2.50 |' for i in range(9)]
        slides = Presentation(sample('cafe.pptx', '\n'.join(lines))).slides
        self.assertEqual(len(slides), 2)
        self.assertEqual(slides[0].placeholders[1].text, 'Coffee and conversation')
        self.assertIn('Item 8', slides[1].placeholders[1].text)

    def assert_text_fits(self, deck, minimum=14):
        """Every text shape: inside the slide, each line within its width, all lines within its height."""
        from PIL import ImageFont
        for slide in deck.slides:
            for shape in slide.shapes:
                if not shape.has_text_frame or not shape.text_frame.text:
                    continue
                self.assertLessEqual(shape.left + shape.width, deck.slide_width)
                self.assertLessEqual(shape.top + shape.height, deck.slide_height)
                frame = shape.text_frame
                for p in frame.paragraphs:
                    self.assertGreaterEqual(p.font.size.pt, minimum)
                    font = ImageFont.truetype(str(Path(writer.FONT_DIR) / 'Arial.ttf'), int(p.font.size.pt))
                    for line in p.text.split('\v'):
                        self.assertLessEqual(font.getlength(line), shape.width.pt - frame.margin_left.pt - frame.margin_right.pt)
                self.assertLessEqual(sum(len(p.text.split('\v')) * p.line_spacing.pt + p.space_after.pt for p in frame.paragraphs),
                                     shape.height.pt - frame.margin_top.pt - frame.margin_bottom.pt)

    @unittest.skipUnless(importlib.util.find_spec('pptx'), 'requires the shipped PowerPoint reader')
    def test_five_requested_slides_stay_five_when_a_menu_and_price_list_are_long(self):
        """Acceptance 2026-11-30, case 13: the model's own deck became eight slides («Menu» three times)."""
        from pptx import Presentation
        deck = Presentation(sample('cornerstone-coffee.pptx', CAFE_DECK))
        self.assertEqual([s.shapes.title.text for s in deck.slides],
                         ['Cornerstone Coffee', 'Menu', 'Prices', 'Opening Hours', 'Contact'])
        self.assert_text_fits(deck)
        shown = ' '.join(
            shape.text_frame.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)
        for item in ('Espresso Macchiato', 'Seasonal cake of the day', 'Hot chocolate',
                     'Seasonal Cake of the Day', '€4.50', 'All prices include VAT'):
            self.assertIn(item, shown)

    def slide_texts(self, deck):
        return [' '.join(shape.text_frame.text for shape in slide.shapes if shape.has_text_frame and shape != slide.shapes.title)
                for slide in deck.slides]

    def bold_body_lines(self, slide):
        return [p.text for p in slide.placeholders[1].text_frame.paragraphs if p.font.bold]

    @unittest.skipUnless(importlib.util.find_spec('pptx'), 'requires the shipped PowerPoint reader')
    def test_sub_headings_under_each_slide_heading_stay_on_their_slide(self):
        """Acceptance run 392c9174e1ad, case 13: «five slides» gave eight, one per # and ## heading."""
        from pptx import Presentation
        deck = Presentation(sample('new-coffee-shop.pptx', HEADED_DECK))
        self.assertEqual([s.shapes.title.text for s in deck.slides],
                         ['Brew & Bloom', 'Our Menu', 'Prices', 'Opening Hours', 'Contact'])
        self.assert_text_fits(deck)
        texts = self.slide_texts(deck)
        self.assertIn('A New Coffee Shop', texts[0])
        self.assertIn('slow mornings', texts[0])
        self.assertIn('Small plates and big-coffee favorites', texts[1])
        self.assertIn('Croissant', texts[2])
        self.assertIn('Come find us', texts[4])
        self.assertIn('Small plates and big-coffee favorites', self.bold_body_lines(deck.slides[1]))
        self.assertIn('try the coffee', deck.slides[4].notes_slide.notes_text_frame.text)

    @unittest.skipUnless(importlib.util.find_spec('pptx'), 'requires the shipped PowerPoint reader')
    def test_a_lone_top_heading_is_the_title_slide_with_its_subtitle(self):
        from pptx import Presentation
        source = ('# Corner Café\nA new place in town\n\n## Menu\n- Espresso\n## Prices\n- Espresso €2.50\n'
                  '## Opening Hours\nEvery day 8–18\n## Contact\nhello@example.com\n')
        deck = Presentation(sample('corner.pptx', source))
        self.assertEqual([s.shapes.title.text for s in deck.slides],
                         ['Corner Café', 'Menu', 'Prices', 'Opening Hours', 'Contact'])
        self.assertEqual(deck.slides[0].slide_layout.name, 'Title Slide')
        self.assertEqual(deck.slides[0].placeholders[1].text, 'A new place in town')
        self.assert_text_fits(deck)

    @unittest.skipUnless(importlib.util.find_spec('pptx'), 'requires the shipped PowerPoint reader')
    def test_sub_headings_below_the_slide_level_are_bold_lines_however_many(self):
        from pptx import Presentation
        source = ('# Menu Deck\n## Menu\n### Coffee\n- Espresso\n### Food\n- Toast\n'
                  '## Prices\n### Drinks\n- Espresso €2.50\n### Food\n- Toast €5\n### Extras\n- Oat milk €0.50\n')
        deck = Presentation(sample('menu-deck.pptx', source))
        self.assertEqual([s.shapes.title.text for s in deck.slides], ['Menu Deck', 'Menu', 'Prices'])
        self.assertEqual(self.bold_body_lines(deck.slides[1]), ['Coffee', 'Food'])
        self.assertEqual(self.bold_body_lines(deck.slides[2]), ['Drinks', 'Food', 'Extras'])
        self.assert_text_fits(deck)

    @unittest.skipUnless(importlib.util.find_spec('pptx'), 'requires the shipped PowerPoint reader')
    def test_one_heading_level_bold_and_short_lines_never_start_a_slide(self):
        from pptx import Presentation
        for mark in ('#', '##'):
            source = (f'{mark} Welcome\nA new café\n{mark} Menu\n**Coffee**\nEspresso\nShort line\n'
                      f'{mark} Contact\n**Phone:** 000\n[pagebreak]\nMore contact lines\n')
            deck = Presentation(sample('one-level.pptx', source))
            self.assertEqual([s.shapes.title.text for s in deck.slides], ['Welcome', 'Menu', 'Contact', ''], mark)
            self.assertIn('Short line', self.slide_texts(deck)[1])
            self.assert_text_fits(deck)

    @unittest.skipUnless(importlib.util.find_spec('pptx'), 'requires the shipped PowerPoint reader')
    def test_a_section_too_long_at_the_minimum_size_continues_on_a_numbered_slide(self):
        from pptx import Presentation
        source = '# Shop\n---\n# Menu\n' + '\n'.join(f'- Item number {i} with a fairly long description of it'
                                                   for i in range(60))
        deck = Presentation(sample('menu.pptx', source))
        titles = [s.shapes.title.text for s in deck.slides]
        self.assertGreater(len(titles), 2)
        self.assertEqual(titles[:3], ['Shop', 'Menu', 'Menu (2)'])
        self.assertEqual(len(set(titles)), len(titles))
        self.assert_text_fits(deck)
        shown = ' '.join(shape.text_frame.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)
        self.assertIn('Item number 59 ', shown)

    @unittest.skipUnless(importlib.util.find_spec('pptx'), 'requires the shipped PowerPoint reader')
    def test_slides_layouts_notes_bullets_and_measured_continuations(self):
        from PIL import ImageFont
        from pptx import Presentation
        extra = 'W' * 1200  # more than one slide holds even at the minimum size
        deck = Presentation(sample('shop.pptx', SLIDES + '## Inventory\n- ' + extra))
        self.assertAlmostEqual(deck.slide_width / deck.slide_height, 16 / 9)
        self.assertEqual(deck.slides[0].slide_layout.name, 'Title Slide')
        slide = deck.slides[1]
        self.assertIn('holiday schedule', slide.notes_slide.notes_text_frame.text)
        self.assertNotIn('Notes:', slide.placeholders[1].text)
        self.assertIn('a:buChar', slide.placeholders[1]._element.xml)
        self.assertGreater(len(deck.slides), 3)
        shown = ''
        for slide in list(deck.slides)[2:]:
            shape = slide.placeholders[1]
            frame = shape.text_frame
            for p in frame.paragraphs:
                font = ImageFont.truetype(str(Path(writer.FONT_DIR) / 'Arial.ttf'), int(p.font.size.pt))
                for line in p.text.split('\v'):
                    self.assertLessEqual(font.getlength(line), shape.width.pt - frame.margin_left.pt - frame.margin_right.pt)
                shown += ''.join(p.text.split())
            self.assertLessEqual(sum(len(p.text.split('\v')) * p.line_spacing.pt + p.space_after.pt for p in frame.paragraphs),
                                 shape.height.pt - frame.margin_top.pt - frame.margin_bottom.pt)
        self.assertEqual(shown, extra)


@unittest.skipUnless(importlib.util.find_spec('pptx'), 'requires the shipped PowerPoint reader')
class PictureTests(unittest.IsolatedAsyncioTestCase):
    async def test_current_user_picture_reaches_the_written_presentation(self):
        import base64
        from unittest.mock import AsyncMock, patch
        from PIL import Image
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
        buf = io.BytesIO()
        Image.new('RGB', (120, 240), 'teal').save(buf, 'PNG')
        data = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
        messages = [{'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': data}}]}]
        store = AsyncMock(return_value='picture-deck')
        with patch.object(writer, 'store', store):
            await writer.Tools().write_file('shop.pptx', SLIDES, __messages__=messages, __user__={'id': 'test'})
        deck = Presentation(io.BytesIO(store.await_args.args[1]))
        picture, = [s for s in deck.slides[0].shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE]
        self.assertEqual(picture.image.blob, buf.getvalue())
        body = deck.slides[0].placeholders[1]
        self.assertLessEqual(body.left + body.width, picture.left)
        self.assertLessEqual(picture.left + picture.width, deck.slide_width)


@unittest.skipUnless(importlib.util.find_spec('fpdf') and importlib.util.find_spec('pypdf'), 'requires the shipped PDF libraries')
class PdfLayoutTests(unittest.TestCase):
    def test_a_section_heading_stays_with_its_first_line_and_bookmark(self):
        from pypdf import PdfReader
        source = '\n'.join(['Introductory line'] * 43 + ['## The next section', 'First sentence of that section.'])
        reader = PdfReader(io.BytesIO(writer.prepare('report.pdf', source)[1]))
        final = reader.pages[-1].extract_text()
        self.assertIn('The next section', final)
        self.assertIn('First sentence', final)
        self.assertEqual(reader.get_destination_page_number(reader.outline[0]), len(reader.pages) - 1)
