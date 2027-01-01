# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import os
import sys

import yaml
from oslotest import base

this_dir = os.path.dirname(sys.modules[__name__].__file__)
repo_dir = os.path.abspath(os.path.join(this_dir, '..'))


def load_yaml(*path):
    with open(os.path.join(repo_dir, *path)) as f:
        return yaml.safe_load(f)


def find_task(tasks, name):
    for task in tasks:
        if task.get('name') == name:
            return task
    raise AssertionError('Task not found: {}'.format(name))


class TestSystemdBindtoWiring(base.BaseTestCase):
    def test_iscsi_handler_has_no_block(self):
        handlers = load_yaml('ansible', 'roles', 'iscsi',
                             'handlers', 'main.yml')

        for handler in handlers:
            self.assertNotIn('block', handler)

        restart_tgtd = find_task(handlers, 'Restart tgtd container')
        self.assertEqual(
            'restart_tgtd.yml',
            restart_tgtd['ansible.builtin.include_tasks'])

    def test_tgtd_restart_task_ordering_and_cinder_recreate_restart(self):
        tasks = load_yaml('ansible', 'roles', 'iscsi',
                          'tasks', 'restart_tgtd.yml')
        names = [task['name'] for task in tasks]

        self.assertEqual([
            'Get container facts before restarting tgtd',
            'Restart tgtd container service',
            'Get container facts after restarting tgtd',
            'Restart cinder-volume container if tgtd was recreated',
        ], names)

        before_facts = tasks[0]
        self.assertEqual(
            'get_containers',
            before_facts['kolla_container_facts']['action'])
        self.assertEqual(
            ['tgtd', 'cinder_volume'],
            before_facts['kolla_container_facts']['name'])

        tgtd_restart = tasks[1]
        self.assertEqual(
            'recreate_or_restart_container',
            tgtd_restart['kolla_container']['action'])

        after_facts = tasks[2]
        self.assertEqual(
            'get_containers',
            after_facts['kolla_container_facts']['action'])
        self.assertEqual(
            ['tgtd'],
            after_facts['kolla_container_facts']['name'])

        cinder_restart = tasks[3]
        self.assertEqual(
            'restart_container',
            cinder_restart['kolla_container']['action'])
        self.assertEqual(
            "{{ ['tgtd'] }}",
            cinder_restart['kolla_container']['systemd_bindto'])

        when = '\n'.join(cinder_restart['when'])
        self.assertIn('cinder_volume_bindto_tgtd_enabled', when)
        self.assertIn('enable_tgtd', when)
        self.assertIn("get('cinder_volume'", when)
        self.assertIn("get('tgtd'", when)
        self.assertIn("get('Id')", when)

    def test_cinder_volume_systemd_bindto_configuration(self):
        cinder_vars = load_yaml('ansible', 'group_vars', 'all',
                                'cinder.yml')
        self.assertIs(False,
                      cinder_vars['cinder_volume_bindto_tgtd_enabled'])

        iscsi_vars = load_yaml('ansible', 'group_vars', 'all', 'iscsi.yml')
        self.assertIn('enable_cinder', iscsi_vars['enable_tgtd'])
        self.assertIn('enable_cinder_backend_lvm', iscsi_vars['enable_tgtd'])
        self.assertIn('cinder_target_helper', iscsi_vars['enable_tgtd'])

        defaults = load_yaml('ansible', 'roles', 'cinder',
                             'defaults', 'main.yml')
        bindto = defaults['cinder_services']['cinder-volume']['systemd_bindto']
        self.assertIn('cinder_volume_bindto_tgtd_enabled', bindto)
        self.assertIn('enable_tgtd', bindto)
        self.assertIn("groups['tgtd']", bindto)

    def test_cinder_precheck_rejects_unsupported_bindto(self):
        tasks = load_yaml('ansible', 'roles', 'cinder',
                          'tasks', 'precheck.yml')
        precheck = find_task(tasks,
                             'Checking cinder-volume bindto tgtd requirements')

        self.assertIn('ansible.builtin.fail', precheck)
        when = '\n'.join(precheck['when'])
        self.assertIn('cinder_volume_bindto_tgtd_enabled', when)
        self.assertIn('not enable_tgtd | bool', when)

    def test_systemd_bindto_propagated_to_container_operations(self):
        files = [
            ('ansible', 'roles', 'cinder', 'handlers', 'main.yml'),
            ('ansible', 'roles', 'cinder', 'tasks', 'reload.yml'),
            ('ansible', 'roles', 'service-stop', 'tasks', 'main.yml'),
            ('ansible', 'roles', 'service-stop', 'tasks', 'iterated.yml'),
            ('ansible', 'roles', 'service-check-containers', 'tasks',
             'main.yml'),
            ('ansible', 'roles', 'service-check-containers', 'tasks',
             'iterated.yml'),
        ]
        for path in files:
            tasks = load_yaml(*path)
            container_tasks = [
                task for task in tasks
                if 'kolla_container' in task
            ]
            self.assertTrue(container_tasks, path)
            for task in container_tasks:
                self.assertIn(
                    'systemd_bindto',
                    task['kolla_container'],
                    '{}: {}'.format(path, task.get('name')))
