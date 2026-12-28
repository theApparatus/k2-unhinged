"""Read-only preconditions for restarting the K2 Plus runtime with one CFS."""

import json
from pathlib import Path
import socket
import time

from .manifest import require, unique_object

KLIPPY = Path('/run/k2-unlocked/klipper/klippy.sock')
HEAD = 'filament_switch_sensor filament_sensor'
BUS = 'serial_485 serial485'
HEATERS = {'extruder': 60, 'heater_bed': 65, 'heater_generic chamber_heater': 60}
COUNTERS = ('send_errors', 'reader_errors', 'crc_errors', 'unmatched', 'disconnects')
# Two of the driver's 5 second idle polls, so the window always contains bus traffic.
BUS_WINDOW = 10
OBJECTS = {
    'webhooks': ['state'], 'print_stats': ['state'], 'idle_timeout': ['state'],
    'virtual_sdcard': ['is_active', 'file_path'],
    'pause_resume': ['is_paused'], 'manual_probe': ['is_active'], 'nozzle_brush': ['stage'],
    'configfile': ['save_config_pending', 'warnings'],
    'motor_control': ['motor_ready', 'is_homing', 'line_hold', 'cut',
                      'serial485_transport_ready', 'nozzle_transport_ready'],
    'motion_report': ['live_velocity', 'live_extruder_velocity'],
    **{name: ['temperature', 'target', 'power'] for name in HEATERS},
    HEAD: ['filament_detected'],
    'box': ['driver_ready', 'data_ready', 'cfs_ready', 'operation', 'startup_phase',
            'rfid_insert_reading_enabled', 'rfid_startup_reading_enabled', 'cut_unfinished',
            'boxes', 'slots', 'recovery', 'loaded_slot', 'load_path', 'filament_sensor_error',
            'filament_detected'],
    'box_api': ['backend_ready', 'active_request_id'],
    BUS: ['connected', 'line_fault', 'blocked_cfs_masks', 'request_worker_alive', 'rx_frames', *COUNTERS],
}


def _number(value):
    require(type(value) in (int, float), 'Unknown heater, motion or time reading')
    return value


def _heaters_and_motion(status):
    for key, limit in HEATERS.items():
        heater = status[key]
        require(_number(heater['target']) == _number(heater['power']) == 0
                and 0 < _number(heater['temperature']) < limit,
                'Turn off all heaters and wait for the printer to cool')
    motion = status['motion_report']
    for field in OBJECTS['motion_report']:
        require(abs(_number(motion[field])) < 0.001, 'Wait for motion to stop')


def _filament(box, head, unit):
    # Klipper numbers four physical slots per address, then the external spool.
    first = (unit['address'] - 1) * 4
    physical = range(first, first + 4)
    require(unit['slots'] == list(physical) and all(type(i) is int for i in unit['slots']),
            'CFS slots do not match the connected unit')
    loaded = box['loaded_slot']
    require(type(loaded) is int and (loaded == -1 or loaded in physical), 'Unknown filament source')
    require(box['filament_sensor_error'] is None and head is (loaded >= 0)
            and box['filament_detected'] is head, 'Check the printhead filament sensor')
    source = box['load_path']['source_slot']
    require((loaded == -1 and source is None) or (loaded >= 0 and type(source) is int and source == loaded),
            'Inconsistent CFS filament path')
    slots = box['slots']
    require(isinstance(slots, list) and len(slots) == 5, 'Unexpected CFS slot count')
    for index, slot in enumerate(slots, start=first):
        require(type(slot['index']) is int and slot['index'] == index
                and slot['external'] is (index == physical.stop) and slot['loaded'] is (index == loaded)
                and type(slot['present']) is bool and (index != loaded or slot['present'])
                and slot['rfid_pending'] is False and slot['rfid_reading'] is False,
                'Check CFS slots and wait for RFID to finish')


def _cfs(status):
    box, api = status['box'], status['box_api']
    require(box['startup_phase'] == 'ready' and box['driver_ready'] is True
            and box['cfs_ready'] is True and box['data_ready'] is True
            and api['backend_ready'] is True, 'Wait for the CFS to become ready')
    require(box['operation'] is None and api['active_request_id'] is None
            and box['recovery']['blocked'] is False and box['cut_unfinished'] is False
            and box['rfid_insert_reading_enabled'] is False
            and box['rfid_startup_reading_enabled'] is False, 'Resolve CFS activity before updating')
    require(isinstance(box['boxes'], list) and len(box['boxes']) == 1, 'Expected one CFS')
    unit = box['boxes'][0]
    require(type(unit['address']) is int and 1 <= unit['address'] <= 4 and unit['online'] is True
            and unit['status'] == 'OK' and unit['state'] in ('IDLE', 'PRINT')
            and unit['fault'] is None, 'Check CFS connection and faults')
    _filament(box, status[HEAD]['filament_detected'], unit)
    bus = status[BUS]
    require(bus['connected'] is True and bus['request_worker_alive'] is True
            and bus['line_fault'] is None and bus['blocked_cfs_masks'] == []
            and all(type(bus[key]) is int and bus[key] >= 0 for key in ('rx_frames', *COUNTERS)),
            'Check the CFS and motor cable')


def _no_job(status):
    # A file can be open while print_stats is still in standby and the
    # virtual SD work timer has not started yet.
    sd = status['virtual_sdcard']
    require(sd['is_active'] is False and sd['file_path'] is None
            and status['pause_resume']['is_paused'] is False
            and status['print_stats']['state'] not in ('printing', 'paused'),
            'A print is loaded, active or paused')


def check_status(status):
    try:
        _no_job(status)
        require(status['webhooks']['state'] == 'ready'
                and status['print_stats']['state'] in ('standby', 'complete', 'cancelled')
                and status['idle_timeout']['state'] in ('Idle', 'Ready')
                and status['pause_resume']['is_paused'] is False, 'Wait for an idle printer')
        require(status['nozzle_brush']['stage'] == 'idle' and status['manual_probe']['is_active'] is False,
                'Finish nozzle brushing or probing first')
        motor = status['motor_control']
        require(motor['motor_ready'] is True and motor['is_homing'] is False
                and motor['line_hold'] is False and motor['cut']['active'] is False
                and motor['serial485_transport_ready'] is True and motor['nozzle_transport_ready'] is True,
                'Check motor communication and wait for idle motors')
        require(status['configfile']['save_config_pending'] is False
                and status['configfile']['warnings'] == [], 'Resolve pending settings and warnings')
        _heaters_and_motion(status)
        _cfs(status)
    except (TypeError, KeyError, IndexError):
        raise ValueError('Incomplete printer status') from None


def _query(client):
    request = dict(id=1, method='objects/query', params=dict(objects=OBJECTS))
    client.sendall(json.dumps(request).encode() + b'\x03')
    deadline = time.monotonic() + 3
    data = bytearray()
    while b'\x03' not in data:
        remaining = deadline - time.monotonic()
        require(remaining > 0, 'Printer query timed out')
        client.settimeout(remaining)
        chunk = client.recv(4096)
        require(chunk and len(data) + len(chunk) <= 65536, 'Incomplete or excessive printer response')
        data.extend(chunk)
    require(data.endswith(b'\x03'), 'Unexpected data after printer response')
    reply = json.loads(data[:-1], object_pairs_hook=unique_object)
    require(type(reply['id']) is int and reply['id'] == 1 and 'error' not in reply,
            'Unexpected printer response')
    return reply['result']


def _sample(validate=check_status):
    """Query Klippy directly, including after Moonraker has stopped accepting jobs."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(3)
            client.connect(str(KLIPPY))
            result = _query(client)
        # Klipper's get_monotonic() uses CLOCK_MONOTONIC_RAW, not CLOCK_MONOTONIC.
        age = time.clock_gettime(time.CLOCK_MONOTONIC_RAW) - _number(result['eventtime'])
        require(0 <= age < 3, 'Stale printer status')
        validate(result['status'])
        return result['status']
    except (OSError, KeyError, TypeError, OverflowError, RecursionError, json.JSONDecodeError):
        raise ValueError('Could not verify printer status') from None


def check_trial_job():
    """Never interrupt a queued job during online recovery of a failed trial."""
    if KLIPPY.is_socket():
        _sample(_no_job)


def check_klipper():
    """Require an idle printer and a CFS connection without new errors.

    The driver counts errors since it started, so only a change shows a current
    problem. A lower count means the driver restarted during the window.
    """
    before = _sample()[BUS]
    time.sleep(BUS_WINDOW)
    after = _sample()[BUS]
    require(after['rx_frames'] > before['rx_frames']
            and all(after[key] == before[key] for key in COUNTERS),
            'New communication errors. Check the CFS and motor cable')
