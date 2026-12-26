#!/bin/bash
set -euo pipefail
dnf install -y docker
systemctl enable --now docker
sysctl -w net.core.somaxconn=4096
PW=$(aws ssm get-parameter --region ${region} --name /hta/db_password --with-decryption --query Parameter.Value --output text)
aws ecr get-login-password --region ${region} | docker login --username AWS --password-stdin "$(echo ${image} | cut -d/ -f1)"
for pair in primary:${primary}:6432 replica:${replica}:6433; do
  IFS=: read -r name host port <<<"$pair"
  docker run -d --restart always --network host --name pgb-$name \
    -e DB_HOST=$host -e DB_USER=app -e DB_PASSWORD="$PW" -e DB_NAME=app -e LISTEN_PORT=$port \
    -e POOL_MODE=transaction -e AUTH_TYPE=scram-sha-256 -e DEFAULT_POOL_SIZE=10 -e SERVER_TLS_SSLMODE=require \
    edoburu/pgbouncer:latest
done
COMMON="-d --restart always --network host --ulimit nofile=65535 -e AWS_DEFAULT_REGION=${region}
  -e REDIS_URL=rediss://${redis}:6379 -e REDIS_CLUSTER=true -e SQS_URL=${sqs}
  -e PRIMARY_DSN=postgresql://app:$PW@127.0.0.1:6432/app -e REPLICA_DSN=postgresql://app:$PW@127.0.0.1:6433/app"
docker run $COMMON --name api ${image}
docker run $COMMON --name worker ${image} python -m app.worker
