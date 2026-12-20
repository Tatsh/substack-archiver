<!-- markdownlint-configure-file {"MD024": { "siblings_only": true } } -->

# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.1/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [unreleased]

## [0.0.1] - 2026-12-20

### Added

- `substack-archiver` command to archive every publication the signed-in account subscribes to, or
  only the publications given as arguments.
- Each post is saved as raw API JSON (`post.json`, `comments.json`) and as an HTML page with the
  full comment tree. Each publication also gets an HTML index.
- Images and attached files are downloaded, and HTML pages are rewritten to use local copies.
- Podcasts, native video and audio, voiceovers, embedded video (such as YouTube), and text-to-speech
  audio are downloaded with yt-dlp. `--no-tts` skips text-to-speech audio.
- Cookies are read from a browser profile (`--browser`, `--profile`) or from a Netscape cookies
  file (`--cookies`).
- Finished posts are skipped on later runs unless `--refresh` is passed. Posts with partial access
  are fetched again on the next run.
- Progress display and summary statistics through archiver-stats.

[unreleased]: https://github.com/Tatsh/substack-archiver/compare/v0.0.1...HEAD
[0.0.1]: https://github.com/Tatsh/substack-archiver/releases/tag/v0.0.1
