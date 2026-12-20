local utils = import 'utils.libjsonnet';

{
  uses_user_defaults: true,
  description: 'Save Substack content you have access to.',
  keywords: ['command line', 'substack'],
  project_name: 'substack-archiver',
  version: '0.0.1',
  want_main: true,
  security_policy_supported_versions: { '0.0.x': ':white_check_mark:' },
  docs_conf+: {
    config+: {
      intersphinx_mapping+: {
        'archiver-stats': ['https://archiver-stats.readthedocs.io/en/latest/', null],
      },
    },
  },
  pyproject+: {
    project+: {
      scripts: {
        'substack-archiver': 'substack_archiver.main:main',
      },
    },
    tool+: {
      poetry+: {
        dependencies+: {
          'archiver-stats': utils.latestPypiPackageVersionCaret('archiver-stats'),
          requests: utils.latestPypiPackageVersionCaret('requests'),
          'yt-dlp-utils': utils.latestPypiPackageVersionCaret('yt-dlp-utils'),
        },
        group+: {
          dev+: {
            dependencies+: {
              'types-requests': utils.latestPypiPackageVersionCaret('types-requests'),
              'types-yt-dlp': utils.latestPypiPackageVersionCaret('types-yt-dlp'),
            },
          },
          tests+: {
            dependencies+: {
              'requests-mock': utils.latestPypiPackageVersionCaret('requests-mock'),
            },
          },
        },
      },
      uv+: {
        'exclude-newer-package'+: {
          'archiver-stats': false,
          'yt-dlp-utils': false,
        },
      },
    },
  },
  readthedocs+: {
    sphinx+: {
      fail_on_warning: false,
    },
  },
}
