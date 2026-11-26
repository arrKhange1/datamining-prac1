# datamining-prac1

Практика 1 — поиск по Common Crawl (CDX + WARC).

## Установка

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Запуск

```bash
python main.py Пермь --domain pstu.ru --limit 10
python main.py Пермь --domain pstu.ru --limit 5 --show-text
```

| | |
|---|---|
| `keywords` | слова для поиска |
| `--domain` | домен |
| `--limit` | сколько результатов (по умолчанию 10) |
| `--show-text` | подтянуть title и кусок текста из WARC |

В таблице: URL, дата, заголовок, текст (если был `--show-text`).

## Исследовательские запросы

### 1. Пермь / Политех

```bash
python main.py Пермь Политех --domain pstu.ru --limit 10
python main.py Пермь --domain pstu.ru --limit 5 --show-text
```

Без `--show-text`:

![cdx](docs/run-perm-cdx.png)

С `--show-text`:

![show-text](docs/run-perm-show-text.png)

### 2. Кафедра ИТАС

```bash
python main.py ИТАС --domain pstu.ru --limit 10
python main.py ИТАС --domain pstu.ru --limit 3 --show-text
```

### 3. МГУ vs МФТИ

```bash
python main.py МГУ --domain msu.ru --limit 10
python main.py МФТИ --domain mipt.ru --limit 10
```

### 4. Пастернак + Пермь

```bash
python main.py Пастернак --domain wikipedia.org --limit 10
python main.py Пастернак Пермь --domain wikipedia.org --limit 5 --show-text
```
