# -*- coding: utf-8 -*-
from __future__ import print_function

import logging
import os
import sys
import types
import unittest

try:
    from StringIO import StringIO
except ImportError:
    from io import StringIO


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


class GuardApiClient(object):
    """Fake API client that forbids any unexpected real network/business API calls."""

    def __init__(self, api_token=None, *args, **kwargs):
        self.api_token = api_token
        self.calls = []

    def __getattr__(self, name):
        def _forbidden(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            raise AssertionError(
                "Unexpected API client call: {0}(args={1}, kwargs={2})".format(name, args, kwargs)
            )
        return _forbidden


def _load_ute_cloud_with_mocked_clients():
    """Import ute_cloud while mocking API client initialization and file handler side effects."""
    saved_modules = {}
    stubbed_names = [
        'ute_cloud_reservation_api',
        'ute_cloud_reservation_api.api',
        'ute_cloud_reservation_api.exception',
        'ute_cloud_dispatcher_api',
        'ute_cloud_dispatcher_api.api',
        'ute_cloud_common_api',
        'ute_cloud_common_api.exception',
    ]
    for mod_name in stubbed_names:
        saved_modules[mod_name] = sys.modules.get(mod_name)

    common_exc = types.ModuleType('ute_cloud_common_api.exception')
    for exc_name in [
        'ApiException',
        'ApiUnknownException',
        'ApiParametersValidationFailException',
        'ApiDataDecodeException',
        'ApiConnectionException',
        'ApiUnauthorizedException',
        'ApiForbiddenException',
        'ApiActionFailedException',
        'ApiActionNotPermittedException',
    ]:
        setattr(common_exc, exc_name, type(exc_name, (Exception,), {}))

    res_exc = types.ModuleType('ute_cloud_reservation_api.exception')
    for exc_name in [
        'ApiCloudReservationException',
        'ApiMaxReservationCountExceededException',
        'ApiTooEarlyExtendAttemptException',
        'ApiWrongReservationStatusFoundException',
        'ApiDeactivatedTestlineFoundException',
        'ApiTestlineRestrictedAccessFoundException',
        'ApiMaxExtendTimeExceededException',
    ]:
        setattr(res_exc, exc_name, type(exc_name, (Exception,), {}))

    res_api = types.ModuleType('ute_cloud_reservation_api.api')
    res_api.CloudReservationApi = GuardApiClient

    disp_api = types.ModuleType('ute_cloud_dispatcher_api.api')
    disp_api.CloudDispatcherApi = GuardApiClient

    res_pkg = types.ModuleType('ute_cloud_reservation_api')
    res_pkg.api = res_api
    res_pkg.exception = res_exc

    disp_pkg = types.ModuleType('ute_cloud_dispatcher_api')
    disp_pkg.api = disp_api

    common_pkg = types.ModuleType('ute_cloud_common_api')
    common_pkg.exception = common_exc

    orig_file_handler = logging.FileHandler

    class MemoryHandler(logging.NullHandler):
        def __init__(self, *args, **kwargs):
            super(MemoryHandler, self).__init__()

    try:
        sys.modules['ute_cloud_common_api'] = common_pkg
        sys.modules['ute_cloud_common_api.exception'] = common_exc
        sys.modules['ute_cloud_reservation_api'] = res_pkg
        sys.modules['ute_cloud_reservation_api.api'] = res_api
        sys.modules['ute_cloud_reservation_api.exception'] = res_exc
        sys.modules['ute_cloud_dispatcher_api'] = disp_pkg
        sys.modules['ute_cloud_dispatcher_api.api'] = disp_api
        logging.FileHandler = MemoryHandler

        if 'ute_cloud' in sys.modules:
            del sys.modules['ute_cloud']
        import ute_cloud
        return ute_cloud
    finally:
        logging.FileHandler = orig_file_handler
        for mod_name, original in saved_modules.items():
            if original is None:
                sys.modules.pop(mod_name, None)
            else:
                sys.modules[mod_name] = original


ute_cloud = _load_ute_cloud_with_mocked_clients()


class UteCloudCliDispatchTests(unittest.TestCase):
    ACTION_NAMES = [
        'single_run',
        'get_run_status',
        'reserve_servers',
        'remove_black_list',
        'get_reservation_details',
        'extend_reservation',
        'release_one_testline',
        'force_release',
        'get_latest_reservation',
        'single_run_for_17A',
    ]

    def setUp(self):
        self.calls = []
        self._originals = {}
        self._orig_level = ute_cloud.log.level
        self._orig_reservation = ute_cloud._reservation
        self._orig_dispatcher = ute_cloud._dispatcher

        self.guard_reservation = GuardApiClient('test-token')
        self.guard_dispatcher = GuardApiClient('test-token')
        ute_cloud._reservation = self.guard_reservation
        ute_cloud._dispatcher = self.guard_dispatcher
        ute_cloud.log.setLevel(logging.INFO)

        for action_name in self.ACTION_NAMES:
            self._originals[action_name] = getattr(ute_cloud, action_name)
            setattr(ute_cloud, action_name, self._make_recorder(action_name))

    def tearDown(self):
        for action_name, func in self._originals.items():
            setattr(ute_cloud, action_name, func)
        ute_cloud._reservation = self._orig_reservation
        ute_cloud._dispatcher = self._orig_dispatcher
        ute_cloud.log.setLevel(self._orig_level)

    def _make_recorder(self, name):
        def _record(*args, **kwargs):
            self.calls.append((name, args, kwargs))
        return _record

    def _run_with_captured_io(self, argv):
        stdout_buf = StringIO()
        stderr_buf = StringIO()
        orig_stdout = sys.stdout
        orig_stderr = sys.stderr
        try:
            sys.stdout = stdout_buf
            sys.stderr = stderr_buf
            exit_code = None
            try:
                ute_cloud.main(argv)
            except SystemExit as exc:
                exit_code = exc.code
            return exit_code, stdout_buf.getvalue(), stderr_buf.getvalue()
        finally:
            sys.stdout = orig_stdout
            sys.stderr = orig_stderr

    def test_short_s_dispatches_only_to_single_run(self):
        ute_cloud.main(['-s'])
        self.assertEqual(self.calls, [('single_run', (), {})])
        self.assertEqual(self.guard_dispatcher.calls, [])
        self.assertEqual(self.guard_reservation.calls, [])

    def test_long_single_option_is_registered_and_dispatches_to_single_run(self):
        ute_cloud.main(['--single'])
        self.assertEqual(self.calls, [('single_run', (), {})])
        self.assertEqual(self.guard_dispatcher.calls, [])

    def test_short_uppercase_S_dispatches_to_get_run_status(self):
        ute_cloud.main(['-S'])
        self.assertEqual(self.calls, [('get_run_status', (), {})])
        self.assertEqual(self.guard_dispatcher.calls, [])

    def test_long_status_dispatches_to_get_run_status(self):
        ute_cloud.main(['--status'])
        self.assertEqual(self.calls, [('get_run_status', (), {})])
        self.assertEqual(self.guard_dispatcher.calls, [])

    def test_unimplemented_create_option_is_removed_and_rejected(self):
        exit_code, _out, err = self._run_with_captured_io(['--create'])
        self.assertNotEqual(exit_code, 0)
        self.assertIsNotNone(exit_code)
        self.assertIn('--create', err)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.guard_dispatcher.calls, [])

    def test_help_output_matches_registered_options(self):
        for flag in ['-h', '--help']:
            exit_code, out, _err = self._run_with_captured_io([flag])
            self.assertEqual(exit_code, 0)
            for expected in ['-s', '--single', '-S', '--status', '-r', '--reserve', '-R', '--remove', '-v', '--verbose', '--branch']:
                self.assertIn(expected, out)
            self.assertNotIn('--create', out)
            self.assertEqual(self.calls, [])

    def test_help_function_outputs_consistent_usage(self):
        buf = StringIO()
        ute_cloud.help(stream=buf)
        help_text = buf.getvalue()
        self.assertIn('--single', help_text)
        self.assertIn('--status', help_text)
        self.assertNotIn('--create', help_text)

    def test_verbose_flag_enables_debug_before_dispatch(self):
        ute_cloud.main(['-S', '-v'])
        self.assertEqual(ute_cloud.log.level, logging.DEBUG)
        self.assertEqual(self.calls, [('get_run_status', (), {})])

    def test_remaining_cli_options_dispatch_correctly_without_real_api_calls(self):
        cases = [
            (['-r'], [('reserve_servers', (), {})]),
            (['--reserve'], [('reserve_servers', (), {})]),
            (['-R'], [('remove_black_list', (), {})]),
            (['--remove'], [('remove_black_list', (), {})]),
            (['-t'], [('get_reservation_details', (), {})]),
            (['-e'], [('extend_reservation', (), {})]),
            (['-m'], [('release_one_testline', (['laibao', 'loong', 'yahliu'],), {})]),
            (['-f'], [('force_release', (), {})]),
            (['-g'], [('get_latest_reservation', (), {})]),
            (['--branch'], [('single_run_for_17A', (), {})]),
            ([], []),
        ]
        for argv, expected_calls in cases:
            self.calls[:] = []
            ute_cloud.main(argv)
            self.assertEqual(self.calls, expected_calls)
            self.assertEqual(self.guard_dispatcher.calls, [])
            self.assertEqual(self.guard_reservation.calls, [])


if __name__ == '__main__':
    unittest.main()
