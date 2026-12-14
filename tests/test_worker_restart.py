from app.api.routes.jobs import parse_worker_number


def test_parse_worker_number():
    assert parse_worker_number('1') == 1
    assert parse_worker_number('worker_2') == 2
    assert parse_worker_number('worker_3@host') == 3
    try:
        parse_worker_number('worker_4@host')
        raise AssertionError('expected ValueError')
    except ValueError:
        pass
