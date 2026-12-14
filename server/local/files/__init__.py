"""File access for local mode: this computer (LocalFS) and SSH profiles (SFTP).

Routes pick a backend with `registry.files_for(system)`; both speak the same
Tapis-style paths ("/Users/me/images", "/C:/Data" on Windows).
"""
