# Movie streaming

You need Python from python.org. Tick "Add python.exe to PATH" when installing.

1. Double-click `start.bat` and enter your movie folder.
2. If Windows Firewall asks, allow **Private networks** only.
3. On the tablet, on the same Wi-Fi, open the address it prints and sign in with the user and password shown.

MP4 (H.264) plays best. MKV and AVI may not play in the tablet's browser. An `.srt` with the same name as the movie shows as subtitles.
The connection isn't encrypted, so use it only on Wi-Fi you trust and never forward the port on your router.
A new password is made each time. To choose your own, run `py movie_streamer.py "D:\Movies" --ask-password`.
