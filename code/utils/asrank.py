#!  /usr/bin/env python3
__author__ = "Bradley Huffaker"
__email__ = "<bradley@caida.org>"
# This software is Copyright (C) 2018 The Regents of the University of
# California. All Rights Reserved. Permission to copy, modify, and
# distribute this software and its documentation for educational, research
# and non-profit purposes, without fee, and without a written agreement is
# hereby granted, provided that the above copyright notice, this paragraph
# and the following three paragraphs appear in all copies. Permission to
# make commercial use of this software may be obtained by contacting:
#
# Office of Innovation and Commercialization
#
# 9500 Gilman Drive, Mail Code 0910
#
# University of California
#
# La Jolla, CA 92093-0910
#
# (858) 534-5815
#
# invent@ucsd.edu
#
# This software program and documentation are copyrighted by The Regents of
# the University of California. The software program and documentation are
# supplied â€œas isâ€, without any accompanying services from The Regents. The
# Regents does not warrant that the operation of the program will be
# uninterrupted or error-free. The end-user understands that the program
# was developed for research purposes and is advised not to rely
# exclusively on the program for any reason.
#
# IN NO EVENT SHALL THE UNIVERSITY OF CALIFORNIA BE LIABLE TO ANY PARTY FOR
# DIRECT, INDIRECT, SPECIAL, INCIDENTAL, OR CONSEQUENTIAL DAMAGES,
# INCLUDING LOST PR OFITS, ARISING OUT OF THE USE OF THIS SOFTWARE AND ITS
# DOCUMENTATION, EVEN IF THE UNIVERSITY OF CALIFORNIA HAS BEEN ADVISED OF
# THE POSSIBILITY OF SUCH DAMAGE. THE UNIVERSITY OF CALIFORNIA SPECIFICALLY
# DISCLAIMS ANY WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
# WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE. THE
# SOFTWARE PROVIDED HEREUNDER IS ON AN â€œAS ISâ€ BASIS, AND THE UNIVERSITY OF
# CALIFORNIA HAS NO OBLIGATIONS TO PROVIDE MAINTENANCE, SUPPORT, UPDATES,
# ENHANCEMENTS, OR MODIFICATIONS.
#
import argparse
import json
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests


URL = "https://api.asrank.caida.org/v2/graphql"
PAGE_SIZE = 10000


def DownloadQuery(url, query, session=None):
    client = session or requests
    for attempt in range(3):
        try:
            with client.post(url, json={"query": query}, timeout=(10, 90)) as response:
                response.raise_for_status()
                result = response.json()
        except (requests.RequestException, ValueError) as error:
            status = error.response.status_code if isinstance(error, requests.HTTPError) else None
            if attempt == 2 or (status is not None and status not in (408, 429) and status < 500):
                raise RuntimeError(f"{url}: {error}") from error
            time.sleep(2 ** attempt)
            continue
        if result.get("errors") or not result.get("data"):
            raise RuntimeError(f"{url}: invalid GraphQL response: {result.get('errors', result)}")
        return result


def DownloadList(url, fname, function, debug_limit=None, verbose=False):
    path = Path(fname).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    offset = 0
    try:
        with (
            requests.Session() as session,
            NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as stream,
        ):
            temporary = Path(stream.name)
            while debug_limit is None or offset < debug_limit:
                first = PAGE_SIZE if debug_limit is None else min(PAGE_SIZE, debug_limit - offset)
                collection, query = function(first, offset)
                result = DownloadQuery(url, query, session=session)["data"][collection]
                edges = result["edges"]
                if debug_limit is not None:
                    edges = edges[:debug_limit - offset]
                for edge in edges:
                    stream.write(json.dumps(edge["node"], ensure_ascii=False) + "\n")
                offset += len(edges)
                if verbose:
                    print(f"{collection}: {offset}/{result['totalCount']}", flush=True)
                if not result["pageInfo"]["hasNextPage"]:
                    if debug_limit is None and offset != result["totalCount"]:
                        raise ValueError(f"expected {result['totalCount']} {collection} rows, received {offset}")
                    break
                if not edges:
                    raise ValueError(f"empty {collection} page at offset {offset}")
            if not offset:
                raise ValueError("ASRank returned no records")
        temporary.replace(path)
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as error:
        raise RuntimeError(f"{url} -> {path}: {error}") from error
    finally:
        if "temporary" in locals():
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Download CAIDA ASRank v2 data.")
    parser.add_argument("-v", dest="verbose", action="store_true", help="Show page counts")
    parser.add_argument("-a", dest="asns", help="Download ASNs to this JSONL file")
    parser.add_argument("-o", dest="organizations", help="Download organizations to this JSONL file")
    parser.add_argument("-l", dest="asnLinks", help="Download ASN links to this JSONL file")
    parser.add_argument("-q", "-Q", dest="query", help="Run one GraphQL query")
    parser.add_argument("-u", dest="url", default=URL, help="ASRank v2 GraphQL URL")
    parser.add_argument("-d", dest="debug_limit", type=int, help="Download at most this many rows per file")
    args = parser.parse_args()
    if args.debug_limit is not None and args.debug_limit < 1:
        parser.error("-d must be positive")

    downloads = [(args.asns, AsnsQuery), (args.organizations, OrganizationsQuery),
                 (args.asnLinks, AsnLinksQuery)]
    if args.query:
        print(json.dumps(DownloadQuery(args.url, args.query), ensure_ascii=False))
    elif not any(filename for filename, _ in downloads):
        parser.error("provide a query or at least one output file")
    for filename, query in downloads:
        if filename:
            DownloadList(args.url, filename, query, args.debug_limit, args.verbose)
    return 0


def AsnsQuery(first,offset):
    return [
        "asns", 
        """{
        asns(first:%s, offset:%s) {
            totalCount
            pageInfo {
                first
                hasNextPage
            }
            edges {
                node {
                    asn
                    asnName
                    rank
                    organization {
                        orgId
                        orgName
                    }
                    cliqueMember
                    seen
                    longitude
                    latitude
                    cone {
                        numberAsns
                        numberPrefixes
                        numberAddresses
                    }
                    country {
                        iso
                        name
                    }
                    asnDegree {
                        provider
                        peer
                        customer
                        total
                        transit
                        sibling
                    }
                    announcing {
                        numberPrefixes
                        numberAddresses
                    }
                }
            }
        }
    }""" % (first, offset)
    ]

def OrganizationsQuery(first, offset):
    return [
        "organizations",
        """{
        organizations(first:%s, offset:%s) {
            totalCount
            pageInfo {
                first
                hasNextPage
            }
            edges {
                node {
                    orgId
                    orgName
                    rank
                    seen
                    country {
                        iso
                        name
                    }
                    asnDegree {
                        provider
                        peer
                        customer
                        total
                        transit
                        sibling
                    }
                    orgDegree {
                        total
                        transit
                    }
                    cone {
                        numberAsns
                        numberPrefixes
                        numberAddresses
                    }
                }
            }
        }
    }""" % (first,offset)
    ]

def AsnLinksQuery(first, offset):
    return [
        "asnLinks",
        """{
        asnLinks(first:%s, offset:%s) {
            totalCount
            pageInfo {
                first
                hasNextPage
            }
            edges {
                node {
                    relationship
                    asn0 {
                        asn
                    }
                    asn1 {
                        asn
                    }
                    numberPaths
                }
            } 
        }
    }"""  % (first, offset)
    ]

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as error:
        sys.exit(str(error))
