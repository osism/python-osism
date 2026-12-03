# SPDX-License-Identifier: Apache-2.0

import io
import os
import subprocess

from celery import Celery
from loguru import logger
from osism import settings, utils
from osism.tasks import Config

app = Celery("reconciler")
app.config_from_object(Config)


@app.on_after_configure.connect
def setup_periodic_tasks(sender, **kwargs):
    # Runs in every process that configures this app -- beat, the worker, and
    # every CLI or API process sending a task -- and only fills that process's
    # own in-memory schedule. Only beat acts on it, and `osism service beat`
    # runs one beat per task module, so nothing here needs to coordinate with
    # other processes. Do not put a Redis lock here: one held by any other
    # process made a beat started within its lifetime come up without the
    # task, and made every sender wait for it.
    if settings.INVENTORY_RECONCILER_SCHEDULE > 0:
        sender.add_periodic_task(
            settings.INVENTORY_RECONCILER_SCHEDULE, run_on_change.s(), expires=10
        )


@app.task(bind=True, name="osism.tasks.reconciler.run")
def run(self, publish=True):
    # Check if tasks are locked before execution
    utils.check_task_lock_and_exit()

    lock = utils.create_redlock(
        key="lock_osism_tasks_reconciler_run",
        auto_release_time=60,
    )

    if lock.acquire(timeout=20):
        logger.info("RUN /run.sh")

        env = os.environ.copy()

        p = subprocess.Popen(
            "/run.sh",
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
        )

        # Always drain stdout so a chatty /run.sh cannot fill the pipe buffer
        # and deadlock on wait(); only forward the lines when publishing.
        with io.TextIOWrapper(p.stdout, encoding="utf-8") as stdout:
            for line in stdout:
                if publish:
                    utils.push_task_output(self.request.id, line)

        rc = p.wait(timeout=60)

        if publish:
            utils.finish_task_output(self.request.id, rc=rc)

        from pottery import ReleaseUnlockedLock

        try:
            lock.release()
        except ReleaseUnlockedLock:
            logger.warning(
                "Lock auto-released before explicit release (auto_release_time exceeded)"
            )


@app.task(bind=True, name="osism.tasks.reconciler.run_on_change")
def run_on_change(self):
    lock = utils.create_redlock(
        key="lock_osism_tasks_reconciler_run_on_change",
        auto_release_time=60,
    )

    if lock.acquire(timeout=20):
        logger.info("RUN /run.sh")
        p = subprocess.Popen(
            "/run.sh", shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )

        # Drain stdout into the log so a chatty /run.sh cannot fill the pipe
        # buffer and deadlock on wait(); run_on_change publishes nowhere.
        with io.TextIOWrapper(p.stdout, encoding="utf-8") as stdout:
            for line in stdout:
                logger.info(line.rstrip())

        p.wait(timeout=60)

        from pottery import ReleaseUnlockedLock

        try:
            lock.release()
        except ReleaseUnlockedLock:
            logger.warning(
                "Lock auto-released before explicit release (auto_release_time exceeded)"
            )
