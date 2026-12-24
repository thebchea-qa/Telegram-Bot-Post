# Deploy Post Studio on AWS

CloudFront provides the public `https://…cloudfront.net` URL, serves the frontend from private S3,
and forwards `/api/*` to EC2 through a CloudFront VPC origin. No custom hostname or public API
certificate is required. Browser traffic uses HTTPS; the VPC origin connects to Caddy over private
HTTP on port 8081. Caddy forwards to the Python API on loopback port 8080.

## 1. Create the frontend infrastructure

Confirm the EC2 instance meets the [VPC origin prerequisites](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html#vpc-origin-prerequisites).
The VPC needs an internet gateway attached and the origin subnet needs a free private IPv4 address
for the CloudFront network interface. Keep outbound internet access for the Telegram API. If moving
EC2 into a private subnet, provide outbound access (for example through a NAT gateway) and an
administration path before changing the subnet or replacing the instance.

From the repository root in AWS CloudShell or another authorized AWS CLI session, replace
`YOUR_INSTANCE_ID` and `YOUR_PRIVATE_IP_DNS` using **EC2 → Instances → your instance**. Use the
**Private IP DNS name**, not the public DNS name. Deploy the stack in the instance's region:

```sh
aws cloudformation deploy --region ap-south-1 --stack-name post-studio-web \
  --template-file deploy/aws/web.yml \
  --parameter-overrides ApiInstanceId=YOUR_INSTANCE_ID ApiPrivateDnsName=YOUR_PRIVATE_IP_DNS

aws cloudformation describe-stacks --region ap-south-1 --stack-name post-studio-web \
  --query 'Stacks[0].Outputs' --output table
```

Save the `BucketName`, `DistributionId`, and `FrontendUrl` outputs. For a fresh database, create
the first account over loopback before allowing CloudFront to reach the API; CloudFront can forward
API requests even before frontend files are uploaded. In the EC2 security group,
add a **Custom TCP 8081** inbound rule with CloudFront's `CloudFront-VPCOrigins-Service-SG` as its
source. This AWS-managed security group appears after the VPC origin is created. Keep port 8080
closed to inbound traffic and do not expose 8081 publicly. If an OS firewall is active, it must
also allow the VPC origin traffic on port 8081.

## 2. Update the API on EC2

Back up `/var/lib/post-studio/post-studio.db` using SQLite's backup command and retain the existing
encryption key. Once the split version is on GitHub, pull it on EC2 and install the API:

```sh
cd ~/Telegram-Bot-Post
git pull --ff-only
python3 -m venv apps/api/.venv
apps/api/.venv/bin/python -m pip install -r apps/api/requirements.txt
```

With `sudoedit /etc/post-studio.env`, add `POST_STUDIO_ALLOWED_ORIGINS` with the exact `FrontendUrl`
from the stack (no trailing slash). Keep the existing `POST_STUDIO_DB` and `POST_STUDIO_SECRET_KEY`.

Run `sudo systemctl edit post-studio` and add:

```ini
[Service]
WorkingDirectory=/home/ubuntu/Telegram-Bot-Post/apps/api
ExecStart=
ExecStart=/home/ubuntu/Telegram-Bot-Post/apps/api/.venv/bin/python serve.py --host 127.0.0.1 --port 8080
```

On EC2, add this block to `/etc/caddy/Caddyfile`. The API behavior only accepts HTTPS viewers at
CloudFront, so the private listener tells the Python API to mark session cookies `Secure`.

```caddyfile
http://:8081 {
    reverse_proxy 127.0.0.1:8080 {
        header_up X-Forwarded-Proto https
    }
}
```

If you need to keep an existing site available while testing, leave its Caddy block in place and
temporarily add `--static-dir /home/ubuntu/Telegram-Bot-Post/apps/web/public` to `ExecStart`.
Otherwise the private listener can be the entire Caddyfile. Apply the configuration:

```sh
sudo systemctl restart post-studio
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
curl -fsS http://127.0.0.1:8081/api/auth/status
```

Expect `{"needsSetup": false}` on the existing database.

## 3. Publish the frontend

From the repository root, replace `BUCKET_NAME` and `DISTRIBUTION_ID` with the stack outputs:

```sh
npm --prefix apps/web ci
npm --prefix apps/web run build
aws s3 sync apps/web/public/ s3://BUCKET_NAME/ --delete --region ap-south-1
aws cloudfront create-invalidation --distribution-id DISTRIBUTION_ID --paths '/*'
```

Alternatively, use **Actions → Post Studio frontend → Run workflow** on `main`. Configure these
variables in the GitHub `production` environment: `AWS_REGION`, `AWS_WEB_BUCKET`,
`AWS_WEB_DISTRIBUTION_ID`, and `AWS_WEB_DEPLOY_ROLE_ARN`. Use a [GitHub OIDC role](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)
scoped to this repo's `production` environment, and restrict that environment to `main`. The role
needs `s3:ListBucket` on the frontend bucket, `s3:PutObject` and `s3:DeleteObject` on its objects,
and `cloudfront:CreateInvalidation` on this distribution.

## 4. Verify and cut over

1. Open `FrontendUrl`. Confirm `/api/auth/status` returns `{"needsSetup": false}` and sign in with
   the existing account. The new hostname needs a fresh sign-in.
2. Check bot selection, bot management, templates, and sign-out. Send a message and an attachment
   to a test destination you control. The stack starts with a 60-second API origin response timeout;
   if large legitimate uploads time out at CloudFront, review the account quota before increasing
   `ApiReadTimeout`. Check Telegram before retrying any delivery marked **Unknown**.
3. Share the CloudFront URL. If you kept the old site during the transition, remove its Caddy
   block and reload Caddy, close public inbound 80/443 on EC2 if unused, and remove `--static-dir`
   from the systemd override.

For future API updates, pull on EC2, install any dependency changes, and restart `post-studio`.
For frontend-only updates, publish to S3 and invalidate CloudFront. Neither action recreates the
database.
