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


class TokenError(Exception):
    """Не заданы обязательные переменные окружения."""


class EndpointStatusError(Exception):
    """API вернул статус-код, отличный от ожидаемого."""


class ResponseFormatError(Exception):
    """Ответ API не соответствует ожидаемому формату."""


def check_tokens():
    """Проверяет наличие обязательных переменных окружения."""
    required = ['PRACTICUM_TOKEN', 'VK_TOKEN', 'VK_USER_ID']
    missing = [name for name in required if not globals().get(name)]
    if missing:
        missing_str = ', '.join(missing)
        error_message = (
            f'Отсутствуют обязательные переменные окружения: {missing_str}'
        )
        logger.critical(error_message)
        raise TokenError(error_message)


def send_message(vk, message):
    """Отправляет сообщение в VK. True при успехе, False при сбое."""
    logger.info(
        f'Отправка сообщения в VK пользователю {VK_USER_ID}: '
        f'"{message}"'
    )
    try:
        vk.messages.send(
            user_id=VK_USER_ID,
            message=message,
            random_id=vk_api.utils.get_random_id()
        )
        logger.debug(f'Бот отправил сообщение: "{message}"')
        return True
    except (vk_api.exceptions.ApiError, requests.RequestException) as error:
        logger.error(f'Сбой при отправке сообщения в VK: {error}')
        return False


def get_api_answer(timestamp):
    """Делает запрос к API Практикум.Домашка."""
    request_data = {
        'url': ENDPOINT,
        'headers': HEADERS,
        'params': {'from_date': timestamp},
        'timeout': 30,
    }
    logger.info(
        'Начинаем запрос к API: url={url}, '
        'headers={headers}, params={params}'.format(**request_data)
    )
    try:
        response = requests.get(**request_data)
    except requests.RequestException as error:
        raise ConnectionError(f'Ошибка при запросе к API: {error}')

    if response.status_code != HTTPStatus.OK:
        raise EndpointStatusError(
            f'API вернул статус-код {response.status_code}, '
            f'отличный от ожидаемого 200, при запросе к {ENDPOINT}. '
            f'Тело ответа: {response.text}'
        )

    try:
        return response.json()
    except ValueError as error:
        raise ResponseFormatError(f'Ответ API не является JSON: {error}')


def check_response(response):
    """Проверяет, что ответ API соответствует ожидаемой структуре."""
    if not isinstance(response, dict):
        raise TypeError('Ответ API — не словарь')
    if 'homeworks' not in response:
        raise KeyError('В ответе API отсутствует ключ "homeworks"')

    if 'current_date' in response:
        logger.info(f'current_date из ответа API: {response["current_date"]}')
    else:
        logger.info('В ответе API отсутствует ключ "current_date"')

    homeworks = response['homeworks']
    if not isinstance(homeworks, list):
        raise TypeError('Ключ "homeworks" содержит не список')
    return homeworks


def parse_status(homework):
    """Извлекает статус домашней работы и формирует текст сообщения."""
    if not isinstance(homework, dict):
        raise TypeError('Элемент списка домашних работ — не словарь')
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


def send_homeworks(vk, homeworks):
    """Отправляет уведомления по списку работ. True — если все ушли."""
    all_sent = True
    for homework in homeworks:
        message = parse_status(homework)
        if not send_message(vk, message):
            all_sent = False
    return all_sent


def main():
    """Основная логика работы бота."""
    check_tokens()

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
                all_sent = send_homeworks(vk, homeworks)
            else:
                logger.debug('Новых статусов домашних работ нет.')
                all_sent = True

            if all_sent:
                timestamp = response.get('current_date', timestamp)
                sent_errors.clear()
        except Exception as error:
            message = f'Сбой в работе программы: {error}'
            logger.error(message)

            if message not in sent_errors:
                sent_errors.add(message)
                try:
                    send_message(vk, message)
                except Exception as send_error:
                    logger.error(
                        f'Не удалось уведомить об ошибке: {send_error}'
                    )
        finally:
            time.sleep(RETRY_PERIOD)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        logger.info('Бот остановлен пользователем')
        sys.exit(0)
    except TokenError as error:
        logger.critical(f'Бот остановлен: {error}')
        sys.exit(1)
    except Exception as error:
        logger.critical(
            f'Бот остановлен из-за необработанной ошибки: {error}'
        )
        sys.exit(1)
