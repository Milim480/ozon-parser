from selenium import webdriver
import time


def init_webdriver():
    return webdriver.Chrome()


def scroll_down(driver, deep, pixels=500, pause=0.1):
    for _ in range(deep):
        driver.execute_script(f"window.scrollBy(0, {pixels});")
        time.sleep(pause)
