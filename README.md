## SONiC Management Framework Repo

### Build Instruction
Please note that the build instruction in this guide has only been tested on Ubuntu 16.04.
#### Pre-rerequisit
##### User permissions:
	`sudo usermod -aG sudo $USER`
	`sudo usermod -aG docker $USER`

##### Packages to be installed:
	`sudo apt-get install git docker`

#### Steps to build and create an installer
1. git clone https://github.com/project-arlo/sonic-buildimage.git
2. cd sonic-buildimage/
3. sudo modprobe overlay
4. make init
5. make configure PLATFORM=broadcom
6. Run the prefetch python script to download all binaries (see below for the script).
7. To build mgmt-framework container:   
	`BLDENV=stretch make target/docker-sonic-mgmt-framework.gz`
8. To build Debian Stretch, if not already downloaded:   
	`BLDENV=stretch make stretch`
9. To build the ONIE installer:   
	`BLDENV=stretch make target/sonic-broadcom.bin`
 
#### Faster builds
In order to speed up the process of build, you can prefetch the latest debian files from Azure server, and just build what you need.

Here is a python script you could use to fetch latest prebuilt objects (deb, gz, ko, etc) from SONiC Jenkins cluster:

    import os
    import shutil
    import urllib.request
    from html.parser import HTMLParser

    UPSTREAM_PREFIX = 'https://sonic-jenkins.westus2.cloudapp.azure.com/job/broadcom/job/buildimage-brcm-all/lastSuccessfulBuild/artifact/'

    def get_all_bins(target_path, extension):
        """Get all files matching the given extension from the target path"""
        print('Fetching %s*%s' % (target_path, extension))
        os.makedirs(target_path, exist_ok=True)

        req = urllib.request.urlopen(UPSTREAM_PREFIX + target_path)
        data = req.read().decode()

        class Downloader(HTMLParser):
            """Class to parse retrieved data, match against the given extension,
               and download the matching files to the given target directory"""
            def handle_starttag(self, tag, attrs):
                """Handle only <a> tags"""
                if tag == 'a':
                    for attr, val in attrs:
                        if attr == 'href' and val.endswith(extension):
                            self.download_file(val)

            @staticmethod
            def download_file(path):
                filename = os.path.join(target_path, path)
                freq = urllib.request.urlopen(UPSTREAM_PREFIX + target_path + path)

                print('\t%s' % path)
                with open(filename, 'wb') as fp:
                    shutil.copyfileobj(freq, fp)


        parser = Downloader()
        parser.feed(data)
        print()

    get_all_bins('target/debs/stretch/', '.deb')
    get_all_bins('target/files/stretch/', '.ko')
    get_all_bins('target/python-debs/', '.deb')
    get_all_bins('target/python-wheels/', '.whl')
    get_all_bins('target/', '.gz')



##### Incremental builds 
Just clean up the deb's/gz that require re-build, and build again. Here is an exmple:

##### To build deb file for sonic-mgmt-framework

	BLDENV=stretch make target/debs/stretch/sonic-mgmt-framework_1.0-01_amd64.deb-clean
	BLDENV=stretch make target/debs/stretch/sonic-mgmt-framework_1.0-01_amd64.deb
	
##### To build sonic-mgmt-framework docker alone

	BLDENV=stretch make target/docker-sonic-mgmt-framework.gz-clean
	BLDENV=stretch make target/docker-sonic-mgmt-framework.gz

## Bazel source build

See [the native AMD64 Bazel build](tools/bazel/README.md) for source targets, runtime/debug TARs, review dependencies and validation scope.

## Merge queue CI

`.github/workflows/merge-queue.yml` reuses `bazel.yml`
on `merge_group` events for `master`. The stable `Bazel merge queue`
check passes immediately on PRs, so the existing PR Bazel checks remain
optional. On queue commits it requires every reused Bazel workflow to succeed;
failure, cancellation, skipped jobs or missing results do not pass.
The existing Bazel targets, architecture coverage and artifacts are retained.

After merging this change, a repository administrator must:

1. Keep **all existing required PR checks and their app bindings**. Add
   `Bazel merge queue` with GitHub Actions as its source; do not require the
   individual optional PR Bazel jobs instead.
2. Enable **Require merge queue** for `master` in the same branch protection
   or ruleset. Choose a status-check timeout of **120 minutes**, allowing
   time for Bazel execution and runner startup.
3. Ensure Azure uses the YAML CI trigger for
   `gh-readonly-queue/master/*`. On those refs Azure acknowledges the queue
   without running the legacy builds/tests. Ordinary PR and branch validation
   is unchanged.

The required Semgrep job reports skipped on merge groups; its ordinary PR
and branch scans are unchanged.

Approve EasyCLA's merge-queue read permission if the installed GitHub App has
a pending permission request. See the
[EasyCLA merge queue guide](https://docs.linuxfoundation.org/lfx/easycla/v2-current/configuring-merge-queue-on-github-for-branch-protection).

Before broad rollout, enqueue a small PR and confirm Bazel validates the combined
merge-group SHA, the existing required acknowledgements report non-failing
results, and legacy test/scan jobs do not execute on the queue ref. This PR
does not change repository settings or deploy/update any external app.
