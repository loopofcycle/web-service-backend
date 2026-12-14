from service.family_seed import plan_family_catalog_sync


def test_plan_adds_new_files():
    plan = plan_family_catalog_sync(
        scanned=[{'title': 'Door', 'path': 'cat/Door.rfa', 'size': 10}],
        existing=[],
    )
    assert plan['creates'] == [
        {'title': 'Door', 'path': 'cat/Door.rfa', 'size': 10, 'status': 'pending'},
    ]
    assert plan['updates'] == []
    assert plan['missing'] == []
    assert plan['skipped'] == 0


def test_plan_marks_size_change_updated():
    plan = plan_family_catalog_sync(
        scanned=[{'title': 'Door', 'path': 'cat/Door.rfa', 'size': 20}],
        existing=[{
            'title': 'Door',
            'path': 'cat/Door.rfa',
            'size': 10,
            'status': 'synchronized',
        }],
    )
    assert plan['creates'] == []
    assert plan['updates'] == [{
        'path': 'cat/Door.rfa',
        'title': 'Door',
        'size': 20,
        'status': 'updated',
        'size_changed': True,
    }]
    assert plan['missing'] == []


def test_plan_failed_size_change_is_updated():
    plan = plan_family_catalog_sync(
        scanned=[{'title': 'Door', 'path': 'cat/Door.rfa', 'size': 11}],
        existing=[{
            'title': 'Door',
            'path': 'cat/Door.rfa',
            'size': 10,
            'status': 'failed',
        }],
    )
    assert plan['updates'][0]['status'] == 'updated'


def test_plan_pending_keeps_status_on_size_change():
    plan = plan_family_catalog_sync(
        scanned=[{'title': 'Door', 'path': 'cat/Door.rfa', 'size': 11}],
        existing=[{
            'title': 'Door',
            'path': 'cat/Door.rfa',
            'size': 10,
            'status': 'pending',
        }],
    )
    assert plan['updates'][0]['status'] == 'pending'


def test_plan_marks_missing_and_skips_deleted():
    plan = plan_family_catalog_sync(
        scanned=[],
        existing=[
            {'title': 'Gone', 'path': 'a/Gone.rfa', 'size': 1, 'status': 'synchronized'},
            {'title': 'Old', 'path': 'a/Old.rfa', 'size': 1, 'status': 'deleted'},
            {'title': 'Already', 'path': 'a/Already.rfa', 'size': 1, 'status': 'missing'},
        ],
    )
    assert plan['missing'] == [{'path': 'a/Gone.rfa'}]
    assert plan['creates'] == []
    assert plan['restores'] == []


def test_plan_restores_missing_on_same_path():
    plan = plan_family_catalog_sync(
        scanned=[{'title': 'Door', 'path': 'cat/Door.rfa', 'size': 8}],
        existing=[{
            'title': 'Door',
            'path': 'cat/Door.rfa',
            'size': 8,
            'status': 'missing',
        }],
    )
    assert plan['restores'] == [{
        'path': 'cat/Door.rfa',
        'title': 'Door',
        'size': 8,
        'status': 'pending',
    }]
    assert plan['creates'] == []
    assert plan['missing'] == []


def test_plan_restores_moved_file_by_unique_title():
    plan = plan_family_catalog_sync(
        scanned=[{'title': 'Door', 'path': 'other/Door.rfa', 'size': 8}],
        existing=[{
            'title': 'Door',
            'path': 'cat/Door.rfa',
            'size': 8,
            'status': 'synchronized',
        }],
    )
    assert plan['creates'] == []
    assert plan['missing'] == []
    assert plan['restores'] == [{
        'path': 'cat/Door.rfa',
        'new_path': 'other/Door.rfa',
        'title': 'Door',
        'size': 8,
        'status': 'synchronized',
    }]


def test_plan_duplicate_titles_do_not_restore():
    plan = plan_family_catalog_sync(
        scanned=[{'title': 'Door', 'path': 'new/Door.rfa', 'size': 1}],
        existing=[
            {'title': 'Door', 'path': 'a/Door.rfa', 'size': 1, 'status': 'synchronized'},
            {'title': 'Door', 'path': 'b/Door.rfa', 'size': 1, 'status': 'synchronized'},
        ],
    )
    assert plan['creates'] == [
        {'title': 'Door', 'path': 'new/Door.rfa', 'size': 1, 'status': 'pending'},
    ]
    assert {row['path'] for row in plan['missing']} == {'a/Door.rfa', 'b/Door.rfa'}
    assert plan['restores'] == []


def test_plan_skips_unchanged():
    plan = plan_family_catalog_sync(
        scanned=[{'title': 'Door', 'path': r'cat\Door.rfa', 'size': 10}],
        existing=[{
            'title': 'Door',
            'path': 'cat/Door.rfa',
            'size': 10,
            'status': 'synchronized',
        }],
    )
    assert plan['skipped'] == 1
    assert plan['creates'] == []
    assert plan['updates'] == []
    assert plan['missing'] == []
