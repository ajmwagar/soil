#!/usr/bin/env python3
import json, os, re, sys
out=sys.argv[1]
def j(n): return json.load(open(os.path.join(out,n)))
def t(n): return open(os.path.join(out,n)).read().strip()
a=j('alpha-codex-status.json'); b=j('beta-codex-status.json')
ac=j('alpha-codex-consent.json'); cc=j('alpha-claude-consent.json')
codex=j('alpha-codex-usage.json'); claude=j('alpha-claude-usage.json')
s={
 'schema':'fpl.managed-harnesses.mock-qualification@1',
 'host':'agora-one',
 'profiles':['pi','codex','claude-code'],
 'desktop_isolation':{'alpha_home':a['home_dir'],'beta_home':b['home_dir'],'alpha_mock_logged_in':bool(a['mock_auth']),'beta_mock_logged_in':bool(b['mock_auth']),'different_home':a['home_dir']!=b['home_dir']},
 'actual_login':{'codex':{'command':ac['command'],'executed':ac['executed'],'status':int(t('alpha-codex-consent.status'))},'claude':{'command':cc['command'],'executed':cc['executed'],'status':int(t('alpha-claude-consent.status'))}},
 'logout':{'alpha_after_logout_logged_in':bool(j('alpha-codex-status-after-logout.json')['mock_auth']),'user_work_survived':t('alpha-codex-work-survived.txt')=='work_survived'},
 'usage':{'codex_records':len(codex['records']),'claude_records':len(claude['records']),'codex_content_omitted':all(r['content']=='omitted' for r in codex['records']),'claude_content_omitted':all(r['content']=='omitted' for r in claude['records']),'session_label_present':'session_id=' in codex['prometheus']+claude['prometheus'],'prompt_or_auth_present':bool(re.search(r'prompt|authorization|Bearer|must-not-appear',codex['prometheus']+claude['prometheus'],re.I))},
 'consent_modes':{n:j(n)['command'] for n in ['alpha-codex-consent-siwc-app-oauth.json','alpha-codex-consent-api-key.json','alpha-codex-consent-enterprise-access-token.json','alpha-claude-consent-api-key.json']},
 'provider_docs':['https://learn.chatgpt.com/docs/auth','https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server','https://learn.chatgpt.com/docs/enterprise/access-tokens','https://code.claude.com/docs/en/authentication','https://code.claude.com/docs/en/monitoring-usage','https://openai.com/policies/terms-of-use/','https://openai.com/policies/services-agreement/','https://www.anthropic.com/legal/consumer-terms'],
 'cli_presence':t('cli-presence.txt').splitlines(),
 'normalizer_test':t('normalizer-test.txt'),
 'blocked':['Codex actual device/SIWC/API login: user authorization required','Claude actual official login: user authorization required','Loki consent/status/refresh: owner','Bifrost normalized ingest endpoint: owner','Geode scoped handles: owner','Director harness selector: owner'],
}
open(os.path.join(out,'summary.json'),'w').write(json.dumps(s,indent=2)+'\n')
print(json.dumps(s,indent=2))
