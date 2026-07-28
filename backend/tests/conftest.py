import os


# Importing artifex.main configures logging at collection time. Keep test runs
# from writing application logs into the repository runtime directory.
os.environ["ARTIFEX_LOG_FILE_ENABLED"] = "false"
