# gunicorn — the ONE place drive-host's server settings live (the image's CMD runs
# `gunicorn -c gunicorn.conf.py engine:app`). THREADED, as every drive engine: a streamed download or upload
# holds its thread for its whole length, and a sync worker would starve every other request behind it. The
# timeout is the worker's heartbeat, not a request's length, so a long stream is not killed.
bind = "0.0.0.0:8972"
worker_class = "gthread"
workers = 2
threads = 8
timeout = 120
graceful_timeout = 30
keepalive = 5
worker_tmp_dir = "/dev/shm"     # the heartbeat file; a slow disk must not make a busy worker look dead
accesslog = "-"
# The SAME JSON line apitools emits: any-concurrency reads `duration_us` off it to draw a request.
access_log_format = ('{"timestamp":"%(t)s","client_ip":"%(h)s","method":"%(m)s","path":"%(U)s",'
                     '"query":"%(q)s","status":%(s)s,"response_bytes":%(B)s,"user_agent":"%(a)s",'
                     '"duration_us":%(D)s}')
