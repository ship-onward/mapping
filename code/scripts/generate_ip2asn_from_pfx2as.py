"""Generate IPv4 IP-to-ASN artifacts with an offline longest-prefix match."""
import argparse
import csv
import gzip
import json
import pickle
import re
import sys
from datetime import datetime, timezone
from ipaddress import IPv4Address
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from utils.project_paths import output_path, raw_path


DATASET_PATTERN = re.compile(r'routeviews-rv2-(\d{8})-(\d{4})\.pfx2as\.gz')
ORIGIN_SEPARATOR = re.compile(r'[_,]')
CSV_FIELDS = ('ip', 'asn', 'asn_raw', 'prefix', 'prefix_length', 'source')


def latest_pfx2as(directory):
    datasets = [path for path in directory.glob('routeviews-rv2-*.pfx2as.gz')
                if DATASET_PATTERN.fullmatch(path.name) and path.is_file()]
    if not datasets:
        raise FileNotFoundError(f'No RouteViews pfx2as snapshot in {directory}')
    return max(datasets, key=lambda path: path.name)


def load_prefixes(path):
    buckets = {}
    with gzip.open(path, 'rt', encoding='ascii') as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip() or line.startswith('#'):
                continue
            try:
                address, size, origins = line.split()
                length = int(size)
                if not 0 <= length <= 32:
                    raise ValueError(f'invalid IPv4 prefix length {size}')
                network = int(IPv4Address(address)) >> (32 - length)
            except ValueError as error:
                raise ValueError(f'{path}:{line_no}: {error}') from error
            buckets.setdefault(length, {})[network] = sys.intern(origins)
    if not buckets:
        raise ValueError(f'No IPv4 prefixes in {path}')
    return sorted(buckets.items(), reverse=True)


def generate(ip_file, pfx2as_file, destination):
    started = monotonic()
    with ip_file.open('rb') as stream:
        ips = sorted(set(pickle.load(stream)))
    if not ips:
        raise ValueError(f'No IPv4 addresses in {ip_file}')

    buckets = load_prefixes(pfx2as_file)
    source = f'CAIDA RouteViews prefix2as {pfx2as_file.name}'
    match = DATASET_PATTERN.fullmatch(pfx2as_file.name)
    if match:
        timestamp = datetime.strptime(''.join(match.groups()), '%Y%m%d%H%M')
        source = f'CAIDA RouteViews prefix2as {timestamp:%Y-%m-%d %H:%M}'

    destination.mkdir(parents=True, exist_ok=True)
    pickle_name = 'caida_whois_output_v4_default'
    csv_name = 'routeviews_pfx2as_ip_to_asn_v4_default.csv'
    summary_name = 'routeviews_pfx2as_summary_v4_default.json'
    mapping = {}
    asns_by_origin = {}
    with TemporaryDirectory(prefix='.pfx2as-', dir=destination) as temp:
        staging = Path(temp)
        with (staging / csv_name).open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(CSV_FIELDS)
            for ip in ips:
                address = int(IPv4Address(ip))
                for length, bucket in buckets:
                    shift = 32 - length
                    shortened = address >> shift
                    raw_asn = bucket.get(shortened)
                    if raw_asn is None:
                        continue
                    asns = asns_by_origin.get(raw_asn)
                    if asns is None:
                        asns = list(dict.fromkeys(ORIGIN_SEPARATOR.split(raw_asn)))
                        asns_by_origin[raw_asn] = asns
                    mapping[ip] = asns
                    prefix = f'{IPv4Address(shortened << shift)}/{length}'
                    writer.writerow((ip, ';'.join(asns), raw_asn, prefix, length, source))
                    break

        with (staging / pickle_name).open('wb') as stream:
            pickle.dump(mapping, stream, protocol=pickle.HIGHEST_PROTOCOL)
        summary = {
            'ip_version': 4,
            'method': 'offline longest-prefix match',
            'source_dataset': str(pfx2as_file.resolve()),
            'source_dataset_name': source,
            'input_file': str(ip_file.resolve()),
            'total_input_ips': len(ips),
            'loaded_prefixes': sum(len(bucket) for _, bucket in buckets),
            'mapped_ips': len(mapping),
            'missed_ips': len(ips) - len(mapping),
            'coverage_ratio': round(len(mapping) / len(ips), 6),
            'pickle_output': str((destination / pickle_name).resolve()),
            'csv_output': str((destination / csv_name).resolve()),
            'updated_at_utc': datetime.now(timezone.utc).isoformat(),
            'elapsed_seconds': round(monotonic() - started, 2),
        }
        (staging / summary_name).write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
        for filename in (pickle_name, csv_name, summary_name):
            (staging / filename).replace(destination / filename)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--all-ips', type=Path, default=output_path('mapping_outputs/all_ips_v4'))
    parser.add_argument('--pfx2as-file', type=Path, help='Defaults to the newest RouteViews snapshot by filename')
    parser.add_argument('--output-dir', type=Path, default=output_path('ip2as_data'))
    args = parser.parse_args()
    dataset = args.pfx2as_file or latest_pfx2as(raw_path('as_data'))
    print(json.dumps(generate(args.all_ips, dataset, args.output_dir), indent=2))


if __name__ == '__main__':
    main()
