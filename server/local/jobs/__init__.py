"""Jobs in Smart Labeler Local, in place of the Tapis Jobs API.

Job ids are "L-<hex>" for jobs on this computer and "S-<hex>" for jobs on an SSH
profile. They are stored exactly where Tapis job uuids are (protorcd.detect_job_id,
embed_jobs), and the job routes answer for them in the same shape, so the rest of the
server and the client do not need to know where a job ran.
"""
