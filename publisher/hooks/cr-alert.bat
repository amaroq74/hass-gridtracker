@echo off
rem GridTracker2 call roster hook (Windows).
rem Copy into GridTracker2's "Call Roster Scripts" folder and edit the path and broker below.
"%USERPROFILE%\.venvs\gridtracker\Scripts\gridtracker-publish.exe" --host 192.168.1.10 %*
