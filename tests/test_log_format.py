from worker.log_format import format_revit_line


def test_formats_plugin_markers():
    assert format_revit_line('[app_finished];') == 'Revit finished'
    assert format_revit_line('[pid=12]: [file_opened]') == 'Family opened'
    assert format_revit_line('running export with "Door.rfa"') == 'Processing Door.rfa'
    assert format_revit_line("starting cmd='Revit.exe', pid=44") == 'Revit started (pid 44)'


def test_skips_chromium_and_config_noise():
    assert format_revit_line(
        '[0912/133515.365:ERROR:gpu_process_transport_factory.cc(1029)] Lost UI shared context.'
    ) is None
    assert format_revit_line('received config from dict {\'timeout\': 3600}') is None
    assert format_revit_line('DevTools listening on ws://127.0.0.1:8088') is None
