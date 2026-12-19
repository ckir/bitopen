#!/usr/bin/env python3
"""MinIO bucket initialization script using boto3."""

import os
import sys
import time
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


def wait_for_minio(endpoint_url, access_key, secret_key, max_retries=30):
    """Wait for MinIO to be ready."""
    s3 = boto3.client(
        's3',
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=Config(signature_version='s3v4'),
        region_name='us-east-1'
    )
    
    for i in range(max_retries):
        try:
            s3.list_buckets()
            print("MinIO is ready!")
            return s3
        except Exception as e:
            print(f"Waiting for MinIO... ({i+1}/{max_retries}): {e}")
            time.sleep(2)
    
    raise Exception("MinIO did not become ready in time")


def create_bucket(s3, bucket_name):
    """Create a bucket if it doesn't exist."""
    try:
        s3.head_bucket(Bucket=bucket_name)
        print(f"Bucket '{bucket_name}' already exists")
    except ClientError as e:
        if e.response['Error']['Code'] == '404':
            s3.create_bucket(Bucket=bucket_name)
            print(f"Created bucket: {bucket_name}")
        else:
            raise


def set_lifecycle(s3, bucket_name, days, rule_id):
    """Set lifecycle policy on a bucket."""
    lifecycle_config = {
        'Rules': [
            {
                'ID': rule_id,
                'Status': 'Enabled',
                'Expiration': {'Days': days},
                'Filter': {'Prefix': ''}
            }
        ]
    }
    s3.put_bucket_lifecycle_configuration(
        Bucket=bucket_name,
        LifecycleConfiguration=lifecycle_config
    )
    print(f"Set lifecycle policy for bucket '{bucket_name}': expire after {days} days")


def main():
    endpoint_url = os.environ.get('MINIO_ENDPOINT', 'http://minio:9000')
    access_key = os.environ.get('MINIO_ROOT_USER', 'minioadmin')
    secret_key = os.environ.get('MINIO_ROOT_PASSWORD', 'changeme-in-production')
    
    print(f"Connecting to MinIO at {endpoint_url}...")
    
    s3 = wait_for_minio(endpoint_url, access_key, secret_key)
    
    # Define buckets (all private, no anonymous public access)
    buckets = [
        'cryptanalytic-preprints',
        'signals',
        'market-data',
        'backtest-results',
        'model-artifacts',
        'derivative-pricing',
        'portfolio-data',
    ]
    
    for bucket_name in buckets:
        create_bucket(s3, bucket_name)
    
    # Set lifecycle policies
    set_lifecycle(s3, 'market-data', 90, 'ExpireOldMarketData')
    set_lifecycle(s3, 'backtest-results', 365, 'ExpireOldBacktests')
    
    print("All buckets initialized successfully!")


if __name__ == '__main__':
    main()