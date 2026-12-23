from chmonitor import site, telegram

site.RETRY_WAITS = (0, 0)  # retry without waiting
telegram.RETRY_WAITS = (0, 0, 0)
