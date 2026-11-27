"""Repair the committed RedditCrawlerResults.csv.

The committed file was saved through a tool that
  * prepended a UTF-8 BOM, which Korean-locale readers (cp949) show as '癤퓈'
    on the first column name ('癤퓈ost_detail'),
  * lost a few emoji / typographic characters as raw high bytes that are not
    valid UTF-8 (94 bytes in 1080 rows),
  * replaced every comment timestamp with one of two broken strings
    ('07.04.7400', '16.07.7400'), and
  * left 18 rows with an unbalanced quote, so a normal csv reader splits them
    into fragments.

This script rebuilds the file from the raw bytes:
  * rows are recovered by splitting on the row terminator
    ',Reddit,<score>,<date>,<url>' so quotes inside the comment text no longer
    break the structure,
  * text is decoded as UTF-8; bytes that cannot be decoded keep their Latin-1
    letter when it is one used in real words (luné, Rosè, æspa) and are dropped
    when they are the remains of an emoji,
  * the two broken date strings are rewritten with the dates they stand for.
    The comments were collected on 2024-04-21 and 2024-04-22: the dataset was
    committed on 2024-04-22 15:52 KST, every thread in it is from those two
    days, and no thread posted on 2024-04-22 contains a '07.04.7400' row, so
    '07.04.7400' is the 2024-04-21 group and '16.07.7400' the 2024-04-22 group.
    The time of day was destroyed by the same round trip and is not recovered,
    so the value is written as an ISO date,
  * the file is written as plain UTF-8 (no BOM) so no locale reads a BOM as
    part of the first column name.

Usage:  python3 clean_results.py [--in RedditCrawlerResults.csv] [--out ...]
"""
import argparse
import csv
import re

DATE_FIX = {
    '07.04.7400': '2024-04-21',   # 첫 번째 날짜 그룹 (2024-04-21 에 달린 댓글)
    '16.07.7400': '2024-04-22',   # 두 번째 날짜 그룹 (2024-04-22 에 달린 댓글)
}

ROW_END = re.compile(rb',Reddit,(-?\d+),([0-9.]*),([^\r\n]*)\r?\n')
HEADER = ['post_detail', 'platform', 'post_like', 'post_created_time', 'post_source']

# 단어 안에서 실제로 쓰이는 라틴 문자만 남깁니다 (이모지가 깨져 남은 문자는 버림).
KEEP_ACCENTS = set('éèáàüöæñçíóúâêô')


def decode_field(raw):
    """UTF-8 로 디코딩하고, 안 되는 바이트는 라틴 문자이면 살립니다."""
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        chars = []
        for byte in raw:
            try:
                chars.append(bytes([byte]).decode('utf-8'))
            except UnicodeDecodeError:
                try:
                    char = bytes([byte]).decode('cp1252')
                except UnicodeDecodeError:
                    char = ''
                chars.append(char if char.lower() in KEEP_ACCENTS else '')
        return ''.join(chars)


def polish(text):
    """컨트롤 문자/공백/이모지 잔해를 정리합니다."""
    text = ''.join(ch if ord(ch) < 128 or ch.lower() in KEEP_ACCENTS else '' for ch in text)
    text = ''.join(ch for ch in text if ch == '\n' or ch == '\t' or ord(ch) >= 32)
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    text = text.replace('\\"', '"').replace("\\'", "'")
    text = '\n'.join(line.strip() for line in text.split('\n'))
    text = re.sub(r'[ \t]{2,}', ' ', text)
    return text.strip()


def parse_detail(raw):
    """CSV 필드 하나를 풀어서(unquote) 정리합니다."""
    text = decode_field(raw).strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        # 원본 CSV 의 따옴표 인용 한 겹을 벗겨냅니다.
        text = text[1:-1].replace('""', '"')
    return polish(text)


def repair(in_path, out_path):
    raw = open(in_path, 'rb').read()
    if raw.startswith(b'\xef\xbb\xbf'):
        raw = raw[3:]

    rows = []
    pos = raw.find(b'\n') + 1          # 헤더 줄 건너뛰기
    dropped = 0
    for match in ROW_END.finditer(raw):
        detail = parse_detail(raw[pos:match.start()])
        pos = match.end()
        if not detail:
            dropped += 1
            continue
        score = match.group(1).decode()
        date = polish(decode_field(match.group(2)))
        date = DATE_FIX.get(date, date)
        rows.append([detail, 'Reddit', score, date, polish(decode_field(match.group(3)))])

    with open(out_path, 'w', encoding='utf-8', newline='') as fh:
        writer = csv.writer(fh, quoting=csv.QUOTE_MINIMAL, lineterminator='\n')
        writer.writerow(HEADER)
        writer.writerows(rows)

    print(f'{in_path} -> {out_path}')
    print(f'  rows written: {len(rows)} (empty text dropped: {dropped})')
    dates = {}
    for row in rows:
        dates[row[3]] = dates.get(row[3], 0) + 1
    print('  date column:', dates)
    return rows


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--in', dest='inp', default='RedditCrawlerResults.csv')
    ap.add_argument('--out', default='RedditCrawlerResults.csv')
    args = ap.parse_args()
    repair(args.inp, args.out)
