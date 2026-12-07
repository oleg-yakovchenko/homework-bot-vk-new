import logging
import os
import sys
import time
from http import HTTPStatus

import requests
import vk_api
from dotenv import load_dotenv

load_dotenv()


PRACTICUM_TOKEN = os.getenv('PRACTICUM_TOKEN')
VK_TOKEN = os.getenv('VK_TOKEN')
VK_USER_ID = os.getenv('VK_USER_ID')

RETRY_PERIOD = 600
ENDPOINT = 'https://practicum.yandex.ru/api/user_api/homework_statuses/'
HEADERS = {'Authorization': f'OAuth {PRACTICUM_TOKEN}'}


HOMEWORK_VERDICTS = {
    'approved': 'Работа проверена: ревьюеру всё понравилось. Ура!',
    'reviewing': 'Работа взята на проверку ревьюером.',
    'rejected': 'Работа проверена: у ревьюера есть замечания.'
}


logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)

handler = logging.StreamHandler(sys.stdout)
handler.setLevel(logging.DEBUG)

formatter = logging.Formatter(
    '%(asctime)s [%(levelname)s] %(message)s'
)
handler.setFormatter(formatter)

logger.addHandler(handler)


def check_tokens():
    """Проверяет наличие всех обязательных переменных окружения."""
    required = ['PRACTICUM_TOKEN', 'VK_TOKEN', 'VK_USER_ID']
    missing = [name for name in required if not globals().get(name)]
    if missing:
        missing_str = ', '.join(missing)
        logger.critical(
            f'Отсутствуют обязательные переменные окружения: {missing_str}'
        )
        return False
    return True


def send_message(vk, message):
    """Отправляет сообщение в VK."""
    try:
        vk.messages.send(
            user_id=VK_USER_ID,
            message=message,
            random_id=vk_api.utils.get_random_id()
        )
        logger.debug(f'Бот отправил сообщение: "{message}"')
    except Exception as error:
        logger.error(f'Сбой при отправке сообщения в VK: {error}')


def get_api_answer(timestamp):
    """Делает запрос к API Практикум.Домашка."""
    params = {'from_date': timestamp}
    try:
        response = requests.get(
            ENDPOINT, headers=HEADERS, params=params, timeout=30
        )
    except requests.RequestException as error:
        raise ConnectionError(f'Ошибка при запросе к API: {error}')

    if response.status_code != HTTPStatus.OK:
        raise ValueError(
            f'Эндпоинт {ENDPOINT} недоступен. '
            f'Код ответа API: {response.status_code}'
        )

    try:
        return response.json()
    except ValueError as error:
        raise ValueError(f'Ответ API не является JSON: {error}')


def check_response(response):
    """Проверяет, что ответ API соответствует ожидаемой структуре."""
    if not isinstance(response, dict):
        raise TypeError('Ответ API — не словарь')
    if 'homeworks' not in response:
        raise KeyError('В ответе API отсутствует ключ "homeworks"')
    if 'current_date' not in response:
        raise KeyError('В ответе API отсутствует ключ "current_date"')

    homeworks = response['homeworks']
    if not isinstance(homeworks, list):
        raise TypeError('Ключ "homeworks" содержит не список')

    return homeworks


def parse_status(homework):
    """Извлекает статус домашней работы и формирует текст сообщения."""
    if 'homework_name' not in homework:
        raise KeyError('В домашней работе отсутствует ключ "homework_name"')
    if 'status' not in homework:
        raise KeyError('В домашней работе отсутствует ключ "status"')

    homework_name = homework['homework_name']
    status = homework['status']

    if status not in HOMEWORK_VERDICTS:
        raise ValueError(f'Неожиданный статус домашней работы: {status}')

    verdict = HOMEWORK_VERDICTS[status]
    return f'Изменился статус проверки работы "{homework_name}". {verdict}'


def main():
    """Основная логика работы бота."""
    if not check_tokens():
        return

    # Создаем сессию для бота
    vk_session = vk_api.VkApi(token=VK_TOKEN)
    vk = vk_session.get_api()
    timestamp = int(time.time())

    sent_errors = set()

    while True:
        try:
            response = get_api_answer(timestamp)
            homeworks = check_response(response)

            if homeworks:
                for homework in homeworks:
                    message = parse_status(homework)
                    send_message(vk, message)
            else:
                logger.debug('Новых статусов домашних работ нет.')

            timestamp = response.get('current_date', timestamp)

        except Exception as error:
            message = f'Сбой в работе программы: {error}'
            logger.error(message)

            if message not in sent_errors:
                sent_errors.add(message)
                send_message(vk, message)

        time.sleep(RETRY_PERIOD)


if __name__ == '__main__':
    main()
