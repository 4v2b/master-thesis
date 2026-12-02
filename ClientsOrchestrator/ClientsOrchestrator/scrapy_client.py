import sys
import scrapy
from scrapy.crawler import CrawlerProcess


class ResearchSpider(scrapy.Spider):
    name = "research"

    def __init__(self, url, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.start_urls = [url]

    def parse(self, response):
        # Завантажуємо HTML
        yield {}

        # CSS
        for href in response.css('link::attr(href)').getall():
            yield response.follow(href)

        # Images
        for src in response.css('img::attr(src)').getall():
            yield response.follow(src)

        # JS
        for src in response.css('script::attr(src)').getall():
            yield response.follow(src)


if __name__ == "__main__":
    url = sys.argv[1]

    process = CrawlerProcess({
        "LOG_ENABLED": False,
        "DOWNLOAD_DELAY": 0,
    })

    process.crawl(ResearchSpider, url=url)
    process.start()