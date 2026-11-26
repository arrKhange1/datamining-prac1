# datamining-prac1

Практика 1: консольный поиск по архиву [Common Crawl](https://commoncrawl.org/)  
(CDX-индекс + опциональная загрузка текста из WARC).

## Установка

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Использование

```bash
# поиск по ключевым словам
python main.py Пермь Политех --limit 10

# фильтр по домену
python main.py --domain pstu.ru --limit 10

# ключевые слова + домен
python main.py ИТАС --domain pstu.ru --limit 5

# с фрагментом текста страницы (Range-запрос к WARC)
python main.py Пермь --domain pstu.ru --limit 3 --show-text
```

## Аргументы

| Аргумент | Описание |
|---|---|
| `keywords` | одно или несколько ключевых слов |
| `--domain` | фильтр по домену |
| `--limit` | число результатов (по умолчанию 10) |
| `--show-text` | загрузить заголовок и фрагмент текста из WARC |

## Вывод

Таблица: URL, дата архивации, заголовок, фрагмент текста (если `--show-text`).

## Пример исследовательского запроса

```bash
python main.py ИТАС --domain pstu.ru --limit 5 --show-text
```
