"""GitHub-signed short-lived workload identity; no JWT contents are logged."""
import base64
import hashlib
import json
import re
import time
from urllib.request import Request, HTTPRedirectHandler, build_opener

from .policy import Denied, SECURITY, WEB

ISSUER = 'https://token.actions.githubusercontent.com'


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs): raise Denied('HTTP_REDIRECT_REJECTED')


def read_url(url):
    with build_opener(NoRedirects()).open(Request(url, headers={'User-Agent': 'GamerHQ-Staging-Policy'}), timeout=20) as response:
        body = response.read(262145)
    if len(body) > 262144: raise Denied('PUBLIC_METADATA_LIMIT')
    return body


def github(policy, path, read=read_url):
    try: return json.loads(read('https://api.github.com/repos/' + policy['repository'] + path))
    except Denied: raise
    except Exception: raise Denied('GITHUB_POLICY_METADATA_UNAVAILABLE') from None


def owner_protected(environment, owner_id):
    return environment.get('can_admins_bypass') is False and any(
        r.get('type') == 'required_reviewers' and any(str(x.get('reviewer', {}).get('id')) == owner_id for x in r.get('reviewers', []))
        for r in environment.get('protection_rules', []))


def verify(token, policy, operation, challenge, *, read=read_url, now=None):
    from cryptography.hazmat.primitives.asymmetric import rsa, padding
    from cryptography.hazmat.primitives import hashes
    now = int(time.time() if now is None else now)
    def decode(value):
        if not re.fullmatch('[A-Za-z0-9_-]+', value): raise Denied('OIDC_REJECTED')
        return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))
    try:
        if not isinstance(token, str) or len(token) > 20000: raise ValueError()
        parts = token.split('.'); header = json.loads(decode(parts[0])); claims = json.loads(decode(parts[1]))
        if len(parts) != 3 or header.get('alg') != 'RS256' or header.get('typ') != 'JWT' or set(header) - {'alg', 'typ', 'kid', 'x5t', 'x5t#S256'}: raise ValueError()
        jwks = json.loads(read(ISSUER + '/.well-known/jwks'))
        matches = [k for k in jwks['keys'] if k['kid'] == header['kid'] and k['kty'] == 'RSA']
        if len(matches) != 1: raise ValueError()
        key = matches[0]
        numbers = rsa.RSAPublicNumbers(int.from_bytes(decode(key['e']), 'big'), int.from_bytes(decode(key['n']), 'big'))
        public = numbers.public_key()
        if public.key_size < 2048: raise ValueError()
        public.verify(decode(parts[2]), (parts[0] + '.' + parts[1]).encode(), padding.PKCS1v15(), hashes.SHA256())
        env = 'deployment-security' if operation in SECURITY else 'staging-automation'
        owner, repo = policy['repository'].split('/')
        subjects = {f'repo:{owner}/{repo}:environment:{env}', f'repo:{owner}@{policy["ownerId"]}/{repo}@{policy["repositoryId"]}:environment:{env}'}
        expected = {'iss': ISSUER, 'aud': 'gamerhq-staging-automation:' + policy['repositoryId'] + ':' + challenge,
            'repository': policy['repository'], 'repository_id': policy['repositoryId'], 'repository_owner_id': policy['ownerId'],
            'ref': 'refs/heads/main', 'ref_type': 'branch', 'runner_environment': 'github-hosted', 'environment': env}
        if any(claims.get(k) != v for k, v in expected.items()) or claims.get('sub') not in subjects: raise ValueError()
        if claims.get('event_name') != 'workflow_dispatch': raise ValueError()
        if any(type(claims.get(k)) is not int for k in ('iat', 'nbf', 'exp')): raise ValueError()
        if not now - 600 <= claims['iat'] <= now + 30 or claims['nbf'] > now + 30 or not now < claims['exp'] <= claims['iat'] + 600: raise ValueError()
        if not re.fullmatch('[A-Za-z0-9_-]{8,128}', claims.get('jti', '')): raise ValueError()
        if not re.fullmatch('[0-9a-f]{40}', claims.get('workflow_sha', '')) or not re.fullmatch('[1-9][0-9]{0,19}', claims.get('run_id', '')): raise ValueError()
        if operation == 'games-audit':
            filename = 'staging-games-audit.yml'
            digest = policy['gamesAudit']['workflowSha256']
        elif operation == 'tenant-acceptance':
            filename = 'staging-tenant-acceptance.yml'
            digest = policy['tenantAcceptance']['workflowSha256']
        elif operation == 'catalog-preview':
            filename = 'staging-catalog-preview.yml'
            digest = policy['catalogPreviewWorkflowSha256']
        elif operation == 'tenant-pilot-preview':
            filename = 'staging-tenant-pilot-preview.yml'
            digest = policy['tenantPilotWorkflowSha256']
        elif operation == 'tenant-pilot-activation-prepare':
            from .pilot_generation import is_active_upgrade, is_rc5_upgrade, is_rc6_upgrade, is_rc7_upgrade, is_rc8_upgrade, is_rc9_upgrade, is_rc10_upgrade, is_rc11_upgrade, is_rc12_upgrade, is_rc13_upgrade, is_rc14_upgrade, is_rc15_upgrade, is_rc16_upgrade, is_rc17_upgrade, is_rc18_upgrade, is_rc19_upgrade, is_rc20_upgrade, is_rc21_upgrade, is_rc22_upgrade, is_rc23_upgrade, is_rc24_upgrade, is_rc25_upgrade, is_rc26_upgrade, is_rc27_upgrade, is_rc28_upgrade, is_rc29_upgrade, is_rc31_upgrade, is_rc32_upgrade, is_rc33_upgrade
            filename = ('staging-rc33-pilot-prepare.yml' if is_rc33_upgrade(policy) else
                        'staging-rc32-pilot-prepare.yml' if is_rc32_upgrade(policy) else
                        'staging-rc31-pilot-prepare.yml' if is_rc31_upgrade(policy) else
                        'staging-rc29-pilot-prepare.yml' if is_rc29_upgrade(policy) else
                        'staging-rc28-pilot-prepare.yml' if is_rc28_upgrade(policy) else
                        'staging-rc27-pilot-prepare.yml' if is_rc27_upgrade(policy) else
                        'staging-rc26-pilot-prepare.yml' if is_rc26_upgrade(policy) else
                        'staging-rc25-pilot-prepare.yml' if is_rc25_upgrade(policy) else
                        'staging-rc24-pilot-prepare.yml' if is_rc24_upgrade(policy) else
                        'staging-rc23-pilot-prepare.yml' if is_rc23_upgrade(policy) else
                        'staging-rc22-pilot-prepare.yml' if is_rc22_upgrade(policy) else
                        'staging-rc21-pilot-prepare.yml' if is_rc21_upgrade(policy) else
                        'staging-rc20-pilot-prepare.yml' if is_rc20_upgrade(policy) else
                        'staging-rc19-pilot-prepare.yml' if is_rc19_upgrade(policy) else
                        'staging-rc18-pilot-prepare.yml' if is_rc18_upgrade(policy) else
                        'staging-rc17-pilot-prepare.yml' if is_rc17_upgrade(policy) else
                        'staging-rc16-pilot-prepare.yml' if is_rc16_upgrade(policy) else
                        'staging-rc15-pilot-prepare.yml' if is_rc15_upgrade(policy) else
                        'staging-rc14-pilot-prepare.yml' if is_rc14_upgrade(policy) else
                        'staging-rc13-pilot-prepare.yml' if is_rc13_upgrade(policy) else
                        'staging-rc12-pilot-prepare.yml' if is_rc12_upgrade(policy) else
                        'staging-rc11-pilot-prepare.yml' if is_rc11_upgrade(policy) else
                        'staging-rc10-pilot-prepare.yml' if is_rc10_upgrade(policy) else
                        'staging-rc9-pilot-prepare.yml' if is_rc9_upgrade(policy) else
                        'staging-rc8-pilot-prepare.yml' if is_rc8_upgrade(policy) else
                        'staging-rc7-pilot-prepare.yml' if is_rc7_upgrade(policy) else
                        'staging-rc6-pilot-prepare.yml' if is_rc6_upgrade(policy) else
                        'staging-rc5-pilot-prepare.yml' if is_rc5_upgrade(policy) else
                        'staging-rc4-pilot-prepare.yml' if is_active_upgrade(policy) else
                        'staging-tenant-pilot-activation-prepare.yml')
            digest = policy['tenantPilotActivation']['workflowSha256']
        elif operation == 'tenant-pilot-cutover':
            from .pilot_generation import is_active_upgrade, is_rc5_upgrade, is_rc6_upgrade, is_rc7_upgrade, is_rc8_upgrade, is_rc9_upgrade, is_rc10_upgrade, is_rc11_upgrade, is_rc12_upgrade, is_rc13_upgrade, is_rc14_upgrade, is_rc15_upgrade, is_rc16_upgrade, is_rc17_upgrade, is_rc18_upgrade, is_rc19_upgrade, is_rc20_upgrade, is_rc21_upgrade, is_rc22_upgrade, is_rc23_upgrade, is_rc24_upgrade, is_rc25_upgrade, is_rc26_upgrade, is_rc27_upgrade, is_rc28_upgrade, is_rc29_upgrade, is_rc31_upgrade, is_rc32_upgrade, is_rc33_upgrade
            filename = ('staging-rc33-pilot-cutover.yml' if is_rc33_upgrade(policy) else
                        'staging-rc32-pilot-cutover.yml' if is_rc32_upgrade(policy) else
                        'staging-rc31-pilot-cutover.yml' if is_rc31_upgrade(policy) else
                        'staging-rc29-pilot-cutover.yml' if is_rc29_upgrade(policy) else
                        'staging-rc28-pilot-cutover.yml' if is_rc28_upgrade(policy) else
                        'staging-rc27-pilot-cutover.yml' if is_rc27_upgrade(policy) else
                        'staging-rc26-pilot-cutover.yml' if is_rc26_upgrade(policy) else
                        'staging-rc25-pilot-cutover.yml' if is_rc25_upgrade(policy) else
                        'staging-rc24-pilot-cutover.yml' if is_rc24_upgrade(policy) else
                        'staging-rc23-pilot-cutover.yml' if is_rc23_upgrade(policy) else
                        'staging-rc22-pilot-cutover.yml' if is_rc22_upgrade(policy) else
                        'staging-rc21-pilot-cutover.yml' if is_rc21_upgrade(policy) else
                        'staging-rc20-pilot-cutover.yml' if is_rc20_upgrade(policy) else
                        'staging-rc19-pilot-cutover.yml' if is_rc19_upgrade(policy) else
                        'staging-rc18-pilot-cutover.yml' if is_rc18_upgrade(policy) else
                        'staging-rc17-pilot-cutover.yml' if is_rc17_upgrade(policy) else
                        'staging-rc16-pilot-cutover.yml' if is_rc16_upgrade(policy) else
                        'staging-rc15-pilot-cutover.yml' if is_rc15_upgrade(policy) else
                        'staging-rc14-pilot-cutover.yml' if is_rc14_upgrade(policy) else
                        'staging-rc13-pilot-cutover.yml' if is_rc13_upgrade(policy) else
                        'staging-rc12-pilot-cutover.yml' if is_rc12_upgrade(policy) else
                        'staging-rc11-pilot-cutover.yml' if is_rc11_upgrade(policy) else
                        'staging-rc10-pilot-cutover.yml' if is_rc10_upgrade(policy) else
                        'staging-rc9-pilot-cutover.yml' if is_rc9_upgrade(policy) else
                        'staging-rc8-pilot-cutover.yml' if is_rc8_upgrade(policy) else
                        'staging-rc7-pilot-cutover.yml' if is_rc7_upgrade(policy) else
                        'staging-rc6-pilot-cutover.yml' if is_rc6_upgrade(policy) else
                        'staging-rc5-pilot-cutover.yml' if is_rc5_upgrade(policy) else
                        'staging-rc4-pilot-cutover.yml' if is_active_upgrade(policy) else
                        'staging-tenant-pilot-cutover.yml')
            digest = policy['tenantPilotCutover']['workflowSha256']
        elif operation in WEB:
            filename = 'staging-web.yml'
            digest = policy['webDeployment']['workflowSha256']
        elif operation == 'host-promote':
            filename = 'staging-host-promotion.yml'
            digest = policy['hostPromotion']['workflowSha256']
        else:
            filename = 'staging-automation-activate.yml' if operation in SECURITY else 'staging-automation.yml'
            digest = policy['securityWorkflowSha256' if operation in SECURITY else 'routineWorkflowSha256']
        if claims.get('workflow_ref') != policy['repository'] + '/.github/workflows/' + filename + '@refs/heads/main': raise ValueError()
        workflow = read('https://raw.githubusercontent.com/' + policy['repository'] + '/' + claims['workflow_sha'] + '/.github/workflows/' + filename)
        if hashlib.sha256(workflow).hexdigest() != digest: raise ValueError()
        if operation in SECURITY:
            if not owner_protected(github(policy, '/environments/deployment-security', read), policy['ownerId']): raise ValueError()
            reviews = github(policy, '/actions/runs/' + claims['run_id'] + '/approvals', read)
            if not any(r.get('state') == 'approved' and str(r.get('user', {}).get('id')) == policy['ownerId'] and
                any(e.get('name') == 'deployment-security' for e in r.get('environments', [])) for r in reviews): raise ValueError()
        return claims
    except Denied: raise
    except Exception: raise Denied('OIDC_REJECTED') from None
