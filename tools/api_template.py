"""Minimal SVLink Web API client: upload credentials internally, Task ID for reads."""
import argparse
import time
import requests


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('base_url', help='For example: https://sdfa.example.org/svlink/api/v1')
    parser.add_argument('vcf')
    parser.add_argument('--resources', default='gene', help='Comma-separated available annotation resource IDs')
    parser.add_argument('--assembly', choices=('GRCh37', 'GRCh38', 'T2T-CHM13v2.0'), default='GRCh38',
                        help='Input coordinate assembly; selected resources must match. No liftover is performed.')
    args = parser.parse_args()
    base = args.base_url.rstrip('/')
    with open(args.vcf, 'rb') as handle:
        response = requests.post(base + '/files/upload', files={'file': handle}, timeout=120)
    response.raise_for_status()
    uploaded = response.json()
    response = requests.post(base + '/tasks/annotate', json={
        'inputFileIds': [uploaded['fileId']],
        'uploadTokens': {uploaded['fileId']: uploaded['accessToken']},
        'parameters': {'assembly': args.assembly, 'annotation_resources': args.resources.split(',')},
    }, timeout=30)
    response.raise_for_status()
    task_id = response.json()['taskId']
    print('Task ID:', task_id)
    print('Bookmark:', base.removesuffix('/api/v1') + '/monitor/' + task_id)
    while True:
        response = requests.get(base + '/tasks/' + task_id, timeout=30)
        response.raise_for_status()
        status = response.json()
        print(status['status'], status.get('progressPercent', 0))
        if status['status'] not in ('QUEUED', 'RUNNING'):
            break
        time.sleep(5)
    if status['status'] in ('COMPLETED', 'COMPLETED_WITH_ERRORS'):
        response = requests.get(base + '/tasks/' + task_id + '/overview', timeout=30)
        response.raise_for_status()
        print(response.json())


if __name__ == '__main__':
    main()
