"""Reviewed policy generation following the completed primary-only recovery.

This module does not start containers, write SQLite or contact Discord.
Enrollment calls the transition under the existing protected operation lock.
"""
import hashlib
import json
import re

from .policy import Denied

BASELINE_COMMIT = '8f450533ec0c9589b6fa375e34bd951f91dff419'
BASELINE_ARCHIVE = 'b84ed81d4371112634200021f24b43f436ac8113c4ecf6d273cd95daeca573e8'
BASELINE_IMAGE = 'sha256:d308a43d80737c26b92a3aea2ef9d822f7aa2987fd701a56e354df722672818b'
GENERATION = {'id': 'recovered-primary-v2', 'baselineCommit': BASELINE_COMMIT,
              'baselineImage': BASELINE_IMAGE, 'baselineAdmission': 'PRIMARY_ONLY',
              'incidentActivationRun': '44283427505'}
COHORT = {'applicationId': '1567098530525351976',
          'guildIds': ['1567098041641738331', '1571908030532948129']}


# Fixed next epoch; never accept a caller-selected baseline, image or release.
ACTIVE_BASELINE_COMMIT = '1899c6f8cc498fefa0510d0e3f70453f6f1aa082'
ACTIVE_BASELINE_ARCHIVE = 'b09ae812bf58fb79bf3b7df21a055d234ec7e4e8dbd5dc84b5cb9dc2bedfa23d'
ACTIVE_BASELINE_IMAGE = 'sha256:f50cc0611c474d38b77cbec0a983043d278c892c628dbaad3ced3c74bb311def'
ACTIVE_BASELINE_CI = '44504256668'
RC4_PIN = {'commit': 'bc090665e6ffd24f16cc26b5f67f666c8e3f98a5',
           'archiveSha256': '57e413bcabd60f8f7f4d0a5d8b36636b0e1c062c3809875a11d2e9264d83ba04',
           'ciRun': '45817521196'}
ACTIVE_GENERATION = {'id': 'active-pilot-rc4-v3', 'baselineCommit': ACTIVE_BASELINE_COMMIT,
                     'baselineImage': ACTIVE_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                     'previousGeneration': GENERATION['id']}


# RC5 consumes the previously qualified RC4 artifact and a distinct journal.
RC5_BASELINE_IMAGE = 'sha256:e44566ceb12120ed9f3ecbbc08383f0ff40c6f5c5be9afa2c9f7af6e66a28b18'
RC5_PIN = {'commit': '509e547c6e95c3d3f9d08ea9de98ada9ffbabc5b',
           'archiveSha256': 'a137aa4b0e029316e5280188430e9cbd4bb6e7e91a5b024827131d19804dfe53',
           'ciRun': '46186108803'}
RC5_GENERATION = {'id': 'active-pilot-rc5-v4', 'baselineCommit': RC4_PIN['commit'],
                  'baselineImage': RC5_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                  'previousGeneration': ACTIVE_GENERATION['id']}


# RC6 is a new fixed epoch, not a reinterpretation of RC5 authorization.
RC6_BASELINE_IMAGE = 'sha256:f233002ae40337f75f018393036147de1e1d578c9e6ceee1005bcf38d011d0a3'
RC6_PIN = {'commit': '151acb38cfbea47184ed460525701ed8aeee90ce',
           'archiveSha256': '159b874d97503e7ede317ab0f7fb430b8fb32f4507da5a7ea3276fc8cf472a14',
           'ciRun': '46439354261'}
RC6_GENERATION = {'id': 'active-pilot-rc6-v5', 'baselineCommit': RC5_PIN['commit'],
                  'baselineImage': RC6_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                  'previousGeneration': RC5_GENERATION['id']}


# RC7 consumes the exact successfully activated RC6 artifact. Previous
# generations retain their original semantics and journals.
RC7_BASELINE_IMAGE = 'sha256:b975e9b982a1073566577c85e00817e938d1e1e46b7bff91e40c3a2aa8870fac'
RC7_PIN = {'commit': 'a81e8bbbafdb66c89b0c9de13e1759149d426240',
           'archiveSha256': 'ca51bb4f63e5a73a6c8b7aa74a5821eb3514f60593776a357eb1640ecee922e2',
           'ciRun': '46911496933'}
RC7_GENERATION = {'id': 'active-pilot-rc7-v6', 'baselineCommit': RC6_PIN['commit'],
                  'baselineImage': RC7_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                  'previousGeneration': RC6_GENERATION['id']}


# RC8 is a distinct immutable epoch with the successful RC7 fallback.
RC8_BASELINE_IMAGE = 'sha256:c8ca164548f3fb25a13125514af01995af7a936f2dd3b7ec1caadb4dbdc6b5fa'
RC8_PIN = {'commit': 'f62782f8ac5bb0bcbd1f220753ce19865de5c242',
           'archiveSha256': '9bda3c4f88218c6c4b866170f1b1147d536a1395e97f42fa696cc32e77617a94',
           'ciRun': '47318456512'}
RC8_GENERATION = {'id': 'active-pilot-rc8-v7', 'baselineCommit': RC7_PIN['commit'],
                  'baselineImage': RC8_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                  'previousGeneration': RC7_GENERATION['id']}


# RC9 is a distinct immutable epoch with the successful RC8 fallback.
RC9_BASELINE_IMAGE = 'sha256:c7a4df468f7823ca4af113156de5f19e39a23b9dafc68c1c1b3de222f5d7b722'
RC9_PIN = {'commit': '3c8a728823566915228bf732e9140d384f812ee8',
           'archiveSha256': '94a87e77cfa58e2a0ff7762df50970e4aa871d64ec7d3510832c64dc7ad7b197',
           'ciRun': '47357190182'}
RC9_GENERATION = {'id': 'active-pilot-rc9-v8', 'baselineCommit': RC8_PIN['commit'],
                  'baselineImage': RC9_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                  'previousGeneration': RC8_GENERATION['id']}


# RC10 pins the exact qualified application and the last successful RC9 image.
# Enrollment must freshly attest this historical baseline before any write.
RC10_BASELINE_IMAGE = 'sha256:617b2e2e28e847d6b67b088d802eef047548cd8e7d313f4e12fdb1db253b7c42'
RC10_PIN = {'commit': 'bfd25676fd04c16fdaa213f5a935caf88cf2c7d2',
            'archiveSha256': 'e8caeae580480b51d5c6575c6bbca76a8f21b3871093f656903f85a7d06dcca2',
            'ciRun': '47510997144'}
RC10_GENERATION = {'id': 'active-pilot-rc10-v9', 'baselineCommit': RC9_PIN['commit'],
                   'baselineImage': RC10_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC9_GENERATION['id']}


# Separate RC11 epoch; never reinterpret an earlier authorization.
RC11_BASELINE_IMAGE = 'sha256:b8b6bc2a2366411e31307d02a3aa80c867cfd467fbabe3058a62677b2fcaa9e7'
RC11_PIN = {'commit': '51649ca374875bd0349ec0ab1059691aded2d341',
            'archiveSha256': 'df088f52df19b7555b11328f0911b3329cf287c19af77035396d108d0fa502d0',
            'ciRun': '47550984180'}
RC11_GENERATION = {'id': 'active-pilot-rc11-v10', 'baselineCommit': RC10_PIN['commit'],
                   'baselineImage': RC11_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC10_GENERATION['id']}


# RC12 is independently authorized; the successful RC11 image is its fallback.
RC12_BASELINE_IMAGE = 'sha256:8c9842baa79adbc68f8d1c3194f24a501ee09611c26476049a41847a7119e135'
RC12_PIN = {'commit': 'fb273085a728e80c5010f26311f18f914b6e3fb0',
            'archiveSha256': 'e6c11ad37bf72fad07bc225d5b2bc3f80464df4a3c4312f23ecfdf656709ef48',
            'ciRun': '47700788948'}
RC12_GENERATION = {'id': 'active-pilot-rc12-v11', 'baselineCommit': RC11_PIN['commit'],
                   'baselineImage': RC12_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC11_GENERATION['id']}


# RC13 is bound to the exact exported Hotfix and the terminal RC12 fallback.
RC13_BASELINE_IMAGE = 'sha256:f582804c375c36f5b014f786b9766d40b15019959f3e31594686fc015249fdd7'
RC13_PIN = {'commit': 'db67394c74fdf44ad3c1402be9c58bb64542d54d',
            'archiveSha256': 'ee7cb7b52ae71db392297040ebb5340fff62169e85e94429369182bccf00ad0c',
            'ciRun': '47824685626'}
RC13_GENERATION = {'id': 'active-pilot-rc13-v12', 'baselineCommit': RC12_PIN['commit'],
                   'baselineImage': RC13_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC12_GENERATION['id']}


RC14_BASELINE_IMAGE = 'sha256:ff3ebb5c3e618ac01a7feef52d194dba49c877d4f8aee3bf4502694191b34999'
RC14_PIN = {'commit': 'f038082e234f5440a24322fc3362b1fca9838cc8',
            'archiveSha256': '260ef2f109798c681a9de31ad1ab7ad63b82ec37a1aaf4c497872b1c94eb6fb5',
            'ciRun': '48078959130'}
RC14_GENERATION = {'id': 'active-pilot-rc14-v13', 'baselineCommit': RC13_PIN['commit'],
                   'baselineImage': RC14_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC13_GENERATION['id']}


RC15_BASELINE_IMAGE = 'sha256:1b2d097fcef2763caf5242f4310ea63aee8966a271f535c9ff49fb0ce6e14293'
RC15_PIN = {'commit': 'bd11d95d031541d7faea4203170c6db411ad2843',
            'archiveSha256': '6cff0a8f85f2668455c00186e667149f01b3d30fe0d86820155579e696dfda19',
            'ciRun': '48287588832'}
RC15_GENERATION = {'id': 'active-pilot-rc15-v14', 'baselineCommit': RC14_PIN['commit'],
                   'baselineImage': RC15_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC14_GENERATION['id']}


RC16_BASELINE_IMAGE = 'sha256:1a2357f66a655672b136ce818d40a936c6bc23f83a879b99253fc9f21f952d3c'
RC16_PIN = {'commit': 'f5ec1811eb8858b71310a3a068d225b2f5516aa1',
            'archiveSha256': 'c9c4959735aa1deae1e75dd1a9d6cd61df166b8afb6ab2c5181c9d3fd4e39197',
            'ciRun': '48327055482'}
RC16_GENERATION = {'id': 'active-pilot-rc16-v15', 'baselineCommit': RC15_PIN['commit'],
                   'baselineImage': RC16_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC15_GENERATION['id']}


def is_rc16_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC16_GENERATION


RC17_BASELINE_IMAGE = 'sha256:a4e4c77191884440f3cc91b4d613d66e17cefb7eeb76a6978a78c56a816d6463'
RC17_PIN = {'commit': 'be82e8aa9866a1730a0348028fddcfd1ecf335c3',
            'archiveSha256': '3396c42c82f95771a24d41f1fb21ab983abcf8fce4f988fcc67b792452dc5e74',
            'ciRun': '48348917902'}
RC17_GENERATION = {'id': 'active-pilot-rc17-v16', 'baselineCommit': RC16_PIN['commit'],
                   'baselineImage': RC17_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC16_GENERATION['id']}


def is_rc17_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC17_GENERATION


RC18_BASELINE_IMAGE = 'sha256:a22f28b09be0f33ec04fdc4ed1a4e58e2692986ed32d2b516650abb0bf44c1e2'
RC18_PIN = {'commit': '1528c31c8d16e85d43cf85c7bfe454f657e2eea4',
            'archiveSha256': '114617405ef4a021b134c12364a974d6c7ec363110b234cac3df37d44497e255',
            'ciRun': '48493713896'}
RC18_GENERATION = {'id': 'active-pilot-rc18-v17', 'baselineCommit': RC17_PIN['commit'],
                   'baselineImage': RC18_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC17_GENERATION['id']}


def is_rc18_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC18_GENERATION


RC19_BASELINE_IMAGE = 'sha256:94ab6d3e4c4a563859ae7fd07ea3239d7da462f1e83b9d5a3634ec4a52e974a3'
RC19_PIN = {'commit': '3816966f9d51c6aeff8d5da39ca39e654af9fcae',
            'archiveSha256': '3af85a3c0cb65fb2e4346354aab1181dbe156220cdf375ae119d79ae2024b233',
            'ciRun': '48524683913'}
RC19_GENERATION = {'id': 'active-pilot-rc19-v18', 'baselineCommit': RC18_PIN['commit'],
                   'baselineImage': RC19_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC18_GENERATION['id']}


def is_rc19_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC19_GENERATION

RC20_BASELINE_IMAGE = 'sha256:e58feb1e3b89f58eb2b18a7a8d5cd2d9ca5c7b250bc5d90c458b5b55cf17b52f'
RC20_PIN = {'commit': '94525b417fe0701ff24aa39d13fa75886b47c93b',
            'archiveSha256': '663613393361bd97969b1a76bc818e8f65dd756187f8964de244731cf16a2675',
            'ciRun': '48572952092'}
RC20_GENERATION = {'id': 'active-pilot-rc20-v19', 'baselineCommit': RC19_PIN['commit'],
                   'baselineImage': RC20_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC19_GENERATION['id']}


def is_rc20_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC20_GENERATION


def is_rc15_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC15_GENERATION


def is_rc14_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC14_GENERATION


def is_rc13_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC13_GENERATION


def is_rc12_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC12_GENERATION


def is_rc11_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC11_GENERATION


def is_rc10_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC10_GENERATION


def is_rc9_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC9_GENERATION


def is_rc8_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC8_GENERATION


def is_rc7_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC7_GENERATION


def strict_upgrade_preflight(policy):
    return is_rc6_upgrade(policy) or is_rc7_upgrade(policy) or is_rc8_upgrade(policy) or is_rc9_upgrade(policy) or is_rc10_upgrade(policy) or is_rc11_upgrade(policy) or is_rc12_upgrade(policy) or is_rc13_upgrade(policy) or is_rc14_upgrade(policy) or is_rc15_upgrade(policy) or is_rc16_upgrade(policy) or is_rc17_upgrade(policy) or is_rc18_upgrade(policy) or is_rc19_upgrade(policy) or is_rc20_upgrade(policy) or is_rc21_upgrade(policy) or is_rc22_upgrade(policy) or is_rc23_upgrade(policy) or is_rc24_upgrade(policy) or is_rc25_upgrade(policy) or is_rc26_upgrade(policy) or is_rc27_upgrade(policy) or is_rc28_upgrade(policy) or is_rc29_upgrade(policy) or is_rc31_upgrade(policy) or is_rc32_upgrade(policy) or is_rc33_upgrade(policy)


def is_rc6_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC6_GENERATION


def is_rc5_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC5_GENERATION


def is_active_upgrade(policy):
    return policy.get('tenantPilotGeneration') in (ACTIVE_GENERATION, RC5_GENERATION, RC6_GENERATION, RC7_GENERATION, RC8_GENERATION, RC9_GENERATION, RC10_GENERATION, RC11_GENERATION, RC12_GENERATION, RC13_GENERATION, RC14_GENERATION, RC15_GENERATION, RC16_GENERATION, RC17_GENERATION, RC18_GENERATION, RC19_GENERATION, RC20_GENERATION, RC21_GENERATION, RC22_GENERATION, RC23_GENERATION, RC24_GENERATION, RC25_GENERATION, RC26_GENERATION, RC27_GENERATION, RC28_GENERATION, RC29_GENERATION, RC31_GENERATION, RC32_GENERATION, RC33_GENERATION)


def validate_generation(policy):
    if is_active_upgrade(policy):
        promotion = policy.get('hostPromotion', {})
        cutover = policy.get('tenantPilotCutover', {})
        activation = policy.get('tenantPilotActivation', {})
        rc5 = is_rc5_upgrade(policy)
        rc6 = is_rc6_upgrade(policy)
        rc7 = is_rc7_upgrade(policy)
        rc8 = is_rc8_upgrade(policy)
        rc9 = is_rc9_upgrade(policy)
        rc10 = is_rc10_upgrade(policy)
        rc11 = is_rc11_upgrade(policy)
        rc12 = is_rc12_upgrade(policy)
        rc33 = is_rc33_upgrade(policy)
        rc32 = is_rc32_upgrade(policy)
        rc31 = is_rc31_upgrade(policy)
        rc29 = is_rc29_upgrade(policy)
        rc28 = is_rc28_upgrade(policy)
        rc27 = is_rc27_upgrade(policy)
        rc26 = is_rc26_upgrade(policy)
        rc25 = is_rc25_upgrade(policy)
        rc24 = is_rc24_upgrade(policy)
        rc23 = is_rc23_upgrade(policy)
        rc22 = is_rc22_upgrade(policy)
        rc21 = is_rc21_upgrade(policy)
        rc20 = is_rc20_upgrade(policy)
        rc19 = is_rc19_upgrade(policy)
        rc18 = is_rc18_upgrade(policy)
        rc17 = is_rc17_upgrade(policy)
        rc16 = is_rc16_upgrade(policy)
        rc15 = is_rc15_upgrade(policy)
        rc14 = is_rc14_upgrade(policy)
        rc13 = is_rc13_upgrade(policy)
        baseline = RC32_PIN if rc33 else RC31_PIN if rc32 else RC29_PIN if rc31 else RC28_PIN if rc29 else RC27_PIN if rc28 else RC26_PIN if rc27 else RC25_PIN if rc26 else RC24_PIN if rc25 else RC23_PIN if rc24 else RC22_PIN if rc23 else RC21_PIN if rc22 else RC20_PIN if rc21 else RC19_PIN if rc20 else RC18_PIN if rc19 else RC17_PIN if rc18 else RC16_PIN if rc17 else RC15_PIN if rc16 else RC14_PIN if rc15 else RC13_PIN if rc14 else RC12_PIN if rc13 else RC11_PIN if rc12 else RC10_PIN if rc11 else RC9_PIN if rc10 else RC8_PIN if rc9 else RC7_PIN if rc8 else RC6_PIN if rc7 else RC5_PIN if rc6 else RC4_PIN if rc5 else {'commit': ACTIVE_BASELINE_COMMIT,
                                       'archiveSha256': ACTIVE_BASELINE_ARCHIVE, 'ciRun': ACTIVE_BASELINE_CI}
        candidate = RC33_PIN if rc33 else RC32_PIN if rc32 else RC31_PIN if rc31 else RC29_PIN if rc29 else RC28_PIN if rc28 else RC27_PIN if rc27 else RC26_PIN if rc26 else RC25_PIN if rc25 else RC24_PIN if rc24 else RC23_PIN if rc23 else RC22_PIN if rc22 else RC21_PIN if rc21 else RC20_PIN if rc20 else RC19_PIN if rc19 else RC18_PIN if rc18 else RC17_PIN if rc17 else RC16_PIN if rc16 else RC15_PIN if rc15 else RC14_PIN if rc14 else RC13_PIN if rc13 else RC12_PIN if rc12 else RC11_PIN if rc11 else RC10_PIN if rc10 else RC9_PIN if rc9 else RC8_PIN if rc8 else RC7_PIN if rc7 else RC6_PIN if rc6 else RC5_PIN if rc5 else RC4_PIN
        if (policy.get('tenantPilot') != COHORT
                or promotion.get('commit') != baseline['commit']
                or promotion.get('archiveSha256') != baseline['archiveSha256']
                or cutover.get('fallback') != baseline
                or any(activation.get(key) != value for key, value in candidate.items())
                or 'primaryRecoveryApiRepair' in policy):
            raise Denied('PILOT_CHECKPOINT_REJECTED')
        return
    if (policy.get('tenantPilotGeneration') != GENERATION
            or policy.get('tenantPilot') != COHORT
            or policy.get('hostPromotion', {}).get('commit') != BASELINE_COMMIT
            or policy.get('hostPromotion', {}).get('archiveSha256') != BASELINE_ARCHIVE
            or policy.get('tenantPilotCutover', {}).get('fallback', {}).get('commit') != BASELINE_COMMIT
            or policy['tenantPilotCutover']['fallback'].get('archiveSha256') != BASELINE_ARCHIVE
            or policy.get('tenantPilotActivation', {}).get('commit') == BASELINE_COMMIT
            or 'primaryRecoveryApiRepair' in policy):
        raise Denied('PILOT_CHECKPOINT_REJECTED')


def effective_profile(profile, policy):
    if 'tenantPilotGeneration' not in policy:
        return profile
    validate_generation(policy)
    if (profile.get('environment') != 'staging' or profile.get('stagingBotId') != COHORT['applicationId']
            or profile.get('stagingGuildId') != COHORT['guildIds'][0]
            or profile.get('productionGuildId') in COHORT['guildIds']
            or profile.get('productionBotId') == COHORT['applicationId']):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    return {**profile, 'pilotGeneration': policy['tenantPilotGeneration']['id']}


def generation_documents(policy, profile, state, incident, *, source, candidate, cutover_digest, preparation_digest):
    """Build the atomic transition only from the verified completed incident."""
    repair = incident.get('recoveryApiRepair', {})
    if (state.get('recoveryRequired') is not False or state.get('enabled') is not True
            or state.get('bootstrapVerified') is not True or incident.get('phase') != 'PILOT_ROLLED_BACK'
            or incident.get('activationRun') != GENERATION['incidentActivationRun']
            or repair.get('image') != BASELINE_IMAGE or repair.get('commit') != BASELINE_COMMIT
            or policy.get('tenantPilot') != COHORT
            or profile.get('stagingBotId') != COHORT['applicationId']
            or profile.get('stagingGuildId') != COHORT['guildIds'][0]
            or profile.get('productionGuildId') in COHORT['guildIds']
            or profile.get('productionBotId') == COHORT['applicationId']):
        raise Denied('RECOVERY_REQUIRES_OWNER')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': BASELINE_COMMIT,
                                    'archiveSha256': BASELINE_ARCHIVE},
                  'tenantPilotActivation': {**candidate, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest,
                                        'fallback': {'commit': BASELINE_COMMIT, 'archiveSha256': BASELINE_ARCHIVE,
                                                     'ciRun': candidate['baselineCiRun']}}}
    new_policy['tenantPilotActivation'].pop('baselineCiRun')
    new_policy.pop('primaryRecoveryApiRepair', None)
    validate_generation(new_policy)
    new_profile = {**profile, 'applicationHostCommit': BASELINE_COMMIT, 'baseImage': BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge', 'usedTokens'}}
    new_state.update(approvedImage=BASELINE_IMAGE, pilotGeneration=GENERATION['id'])
    return new_policy, new_profile, new_state


def active_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Pure document construction; the installer must attest files/live identity under the lock.

    Preserve the historical inputs for the existing sealed transition. No live
    operation or owner authorization is performed here.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    pin = policy.get('tenantPilotActivation', {})
    expected = {'baselineImage': BASELINE_IMAGE, 'candidateImage': ACTIVE_BASELINE_IMAGE,
                'fallbackImage': BASELINE_IMAGE, 'generation': GENERATION['id']}
    if (policy.get('tenantPilotGeneration') != GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False or state.get('approvedImage') != BASELINE_IMAGE
            or profile.get('baseImage') != BASELINE_IMAGE or profile.get('applicationHostCommit') != BASELINE_COMMIT
            or pin.get('commit') != ACTIVE_BASELINE_COMMIT or pin.get('archiveSha256') != ACTIVE_BASELINE_ARCHIVE
            or pin.get('ciRun') != ACTIVE_BASELINE_CI
            or prepared.get('candidateCommit') != ACTIVE_BASELINE_COMMIT
            or prepared.get('candidateImage') != ACTIVE_BASELINE_IMAGE
            or prepared.get('fallbackImage') != BASELINE_IMAGE
            or prepared.get('generation') != GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS' or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE' or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {**expected, 'preparedSha256': hashlib.sha256(
                json.dumps(prepared, sort_keys=True, separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', journal.get('baselineContainer', ''))
            or journal.get('activationRun') != '44581943871'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': ACTIVE_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': ACTIVE_BASELINE_COMMIT,
                                    'archiveSha256': ACTIVE_BASELINE_ARCHIVE},
                  'tenantPilotActivation': {**RC4_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest,
                                        'fallback': {'commit': ACTIVE_BASELINE_COMMIT,
                                                     'archiveSha256': ACTIVE_BASELINE_ARCHIVE,
                                                     'ciRun': ACTIVE_BASELINE_CI}}}
    # Retain usedTokens and rate/recovery state. Only discard the now-stale
    # preparation/challenge; original documents belong in sealed history.
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=ACTIVE_BASELINE_IMAGE, pilotGeneration=ACTIVE_GENERATION['id'])
    new_profile = {**profile, 'applicationHostCommit': ACTIVE_BASELINE_COMMIT, 'baseImage': ACTIVE_BASELINE_IMAGE}
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def rc5_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC4 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != ACTIVE_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != ACTIVE_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC5_BASELINE_IMAGE
            or profile.get('baseImage') != ACTIVE_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != ACTIVE_BASELINE_COMMIT
            or prepared.get('candidateCommit') != RC4_PIN['commit']
            or prepared.get('candidateImage') != RC5_BASELINE_IMAGE
            or prepared.get('fallbackImage') != ACTIVE_BASELINE_IMAGE
            or prepared.get('generation') != ACTIVE_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': ACTIVE_GENERATION['id'], 'baselineImage': ACTIVE_BASELINE_IMAGE,
                'candidateImage': RC5_BASELINE_IMAGE, 'fallbackImage': ACTIVE_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '45964257925'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC5_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC4_PIN['commit'],
                                    'archiveSha256': RC4_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC5_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC4_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC4_PIN['commit'], 'baseImage': RC5_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC5_BASELINE_IMAGE, pilotGeneration=RC5_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def rc6_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC5 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC5_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC5_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC6_BASELINE_IMAGE
            or profile.get('baseImage') != RC5_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC4_PIN['commit']
            or prepared.get('candidateCommit') != RC5_PIN['commit']
            or prepared.get('candidateImage') != RC6_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC5_BASELINE_IMAGE
            or prepared.get('generation') != RC5_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC5_GENERATION['id'], 'baselineImage': RC5_BASELINE_IMAGE,
                'candidateImage': RC6_BASELINE_IMAGE, 'fallbackImage': RC5_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '46262609322'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC6_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC5_PIN['commit'],
                                    'archiveSha256': RC5_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC6_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC5_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC5_PIN['commit'], 'baseImage': RC6_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC6_BASELINE_IMAGE, pilotGeneration=RC6_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def rc7_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC6 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC6_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC6_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC7_BASELINE_IMAGE
            or profile.get('baseImage') != RC6_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC5_PIN['commit']
            or prepared.get('candidateCommit') != RC6_PIN['commit']
            or prepared.get('candidateImage') != RC7_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC6_BASELINE_IMAGE
            or prepared.get('generation') != RC6_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC6_GENERATION['id'], 'baselineImage': RC6_BASELINE_IMAGE,
                'candidateImage': RC7_BASELINE_IMAGE, 'fallbackImage': RC6_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '46886969484'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC7_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC6_PIN['commit'],
                                    'archiveSha256': RC6_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC7_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC6_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC6_PIN['commit'], 'baseImage': RC7_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC7_BASELINE_IMAGE, pilotGeneration=RC7_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def rc8_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC7 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC7_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC7_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC8_BASELINE_IMAGE
            or profile.get('baseImage') != RC7_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC6_PIN['commit']
            or prepared.get('candidateCommit') != RC7_PIN['commit']
            or prepared.get('candidateImage') != RC8_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC7_BASELINE_IMAGE
            or prepared.get('generation') != RC7_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC7_GENERATION['id'], 'baselineImage': RC7_BASELINE_IMAGE,
                'candidateImage': RC8_BASELINE_IMAGE, 'fallbackImage': RC7_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '47194034046'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC8_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC7_PIN['commit'],
                                    'archiveSha256': RC7_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC8_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC7_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC7_PIN['commit'], 'baseImage': RC8_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC8_BASELINE_IMAGE, pilotGeneration=RC8_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def rc9_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC8 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC8_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC8_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC9_BASELINE_IMAGE
            or profile.get('baseImage') != RC8_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC7_PIN['commit']
            or prepared.get('candidateCommit') != RC8_PIN['commit']
            or prepared.get('candidateImage') != RC9_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC8_BASELINE_IMAGE
            or prepared.get('generation') != RC8_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC8_GENERATION['id'], 'baselineImage': RC8_BASELINE_IMAGE,
                'candidateImage': RC9_BASELINE_IMAGE, 'fallbackImage': RC8_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '47335411739'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC9_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC8_PIN['commit'],
                                    'archiveSha256': RC8_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC9_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC8_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC8_PIN['commit'], 'baseImage': RC9_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC9_BASELINE_IMAGE, pilotGeneration=RC9_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def rc10_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC9 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC9_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC9_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC10_BASELINE_IMAGE
            or profile.get('baseImage') != RC9_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC8_PIN['commit']
            or prepared.get('candidateCommit') != RC9_PIN['commit']
            or prepared.get('candidateImage') != RC10_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC9_BASELINE_IMAGE
            or prepared.get('generation') != RC9_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC9_GENERATION['id'], 'baselineImage': RC9_BASELINE_IMAGE,
                'candidateImage': RC10_BASELINE_IMAGE, 'fallbackImage': RC9_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '47388101676'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC10_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC9_PIN['commit'],
                                    'archiveSha256': RC9_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC10_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC9_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC9_PIN['commit'], 'baseImage': RC10_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC10_BASELINE_IMAGE, pilotGeneration=RC10_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


# Pure immutable pins: the owner installer uses the OS Python without the
# application dependencies. CI checks equality with rc10_packages descriptors.
RC11_SDK_RELEASE = {
    'sourceReviewed': True, 'allowPrerelease': True, 'repository': 'Duy-Phan96/GamerHQ',
    'distribution': 'gamerhq-skill-sdk', 'version': '0.3.2', 'tag': 'skill-sdk-v0.3.2',
    'reviewedCommit': '00d1fd30141b7bd8f1fe52d33d4ac8ac4000ef67',
    'sha256': 'afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f'}
RC11_SKILL_RELEASE = {
    'sourceReviewed': True, 'allowPrerelease': True,
    'repository': 'Duy-Phan96/gamerhq-skill-event-manager',
    'distribution': 'gamerhq-skill-event-manager', 'version': '0.1.4', 'tag': 'v0.1.4',
    'reviewedCommit': '548f78e57c1a7bc8a4ec2811e9c7f452ac094b30',
    'sha256': 'df264a8f5c600db33a6d623e5a43fd901dba86d26b7366c970870112a0799c68',
    'skillId': 'event-manager', 'runtimeApi': '1',
    'capabilities': ['storage.skill', 'storage.atomic', 'scheduler.jobs', 'discord.resources.manage'],
    'migrationMode': 'backward-compatible'}


def rc11_release_documents(profile, configuration_root):
    """Advance only the current profile references; retain old release files."""
    from pathlib import Path
    root = Path(configuration_root)
    if (profile.get('environment') != 'staging' or Path(profile['configurationRoot']) != root
            or not root.is_absolute()
            or set(profile['approvedCapabilities'].get('event-manager', ())) != set(RC11_SKILL_RELEASE['capabilities'])
            or not {RC11_SDK_RELEASE['repository'], RC11_SKILL_RELEASE['repository']} <= set(profile['trustedRepositories'])):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    sdk = root / 'rc11-releases/sdk.release.json'
    skill = root / 'rc11-releases/event-manager.release.json'
    if set(map(str, (sdk, skill))) & {profile['releaseFile'], profile['sdkReleaseFile']}:
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    return {**profile, 'sdkReleaseFile': str(sdk), 'releaseFile': str(skill),
            'sdkVersion': RC11_SDK_RELEASE['version'],
            'sdkWheel': 'gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
            'sdkSha256': RC11_SDK_RELEASE['sha256']}, {
                'sdkRelease': (sdk, encode(RC11_SDK_RELEASE)),
                'skillRelease': (skill, encode(RC11_SKILL_RELEASE))}


def require_rc10_terminal_packages(prepared):
    """Pure reproduction of the historical exact package/restore contract."""
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or prepared.get('packageQualification') != {
                'state': 'RC10_PACKAGES_OFFLINE_VERIFIED', 'candidateImage': RC11_BASELINE_IMAGE,
                'candidateCommit': RC10_PIN['commit'], 'sdkVersion': RC11_SDK_RELEASE['version'],
                'sdkSha256': RC11_SDK_RELEASE['sha256'], 'skillVersion': RC11_SKILL_RELEASE['version'],
                'skillSha256': RC11_SKILL_RELEASE['sha256'], 'gatewayStarted': False,
                'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC11_BASELINE_IMAGE,
                'fallbackImage': RC10_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': RC11_SKILL_RELEASE['version'],
                'fallbackVersion': '0.1.2', 'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')


def rc11_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC10 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC10_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC10_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC11_BASELINE_IMAGE
            or profile.get('baseImage') != RC10_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC9_PIN['commit']
            or prepared.get('candidateCommit') != RC10_PIN['commit']
            or prepared.get('candidateImage') != RC11_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC10_BASELINE_IMAGE
            or prepared.get('generation') != RC10_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC10_GENERATION['id'], 'baselineImage': RC10_BASELINE_IMAGE,
                'candidateImage': RC11_BASELINE_IMAGE, 'fallbackImage': RC10_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '47539177083'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Old descriptors are advanced by the installer.
    require_rc10_terminal_packages(prepared)
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC11_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC10_PIN['commit'],
                                    'archiveSha256': RC10_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC11_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC10_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC10_PIN['commit'], 'baseImage': RC11_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC11_BASELINE_IMAGE, pilotGeneration=RC11_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def require_rc11_terminal_packages(prepared):
    """Pure terminal proof check usable by the OS-Python enrollment installer."""
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    package = prepared.get('packageQualification')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or not 18 < package['candidateLayers'] <= 22
            or package != {
                'state': 'SHALLOW_PACKAGES_OFFLINE_VERIFIED', 'candidateImage': RC12_BASELINE_IMAGE,
                'candidateCommit': RC11_PIN['commit'],
                'publicImage': 'sha256:471c58138ebb967f0cd35468f53c9c8444b68115b7cc1627e37f729d379f6c0d',
                'publicLayers': 18, 'candidateLayers': package['candidateLayers'],
                'sdkVersion': RC11_SDK_RELEASE['version'], 'sdkSha256': RC11_SDK_RELEASE['sha256'],
                'skillVersion': RC11_SKILL_RELEASE['version'], 'skillSha256': RC11_SKILL_RELEASE['sha256'],
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC12_BASELINE_IMAGE,
                'fallbackImage': RC11_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': RC11_SKILL_RELEASE['version'],
                'fallbackVersion': RC11_SKILL_RELEASE['version'], 'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')


def rc12_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC11 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC11_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC11_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC12_BASELINE_IMAGE
            or profile.get('baseImage') != RC11_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC10_PIN['commit']
            or prepared.get('candidateCommit') != RC11_PIN['commit']
            or prepared.get('candidateImage') != RC12_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC11_BASELINE_IMAGE
            or prepared.get('generation') != RC11_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC11_GENERATION['id'], 'baselineImage': RC11_BASELINE_IMAGE,
                'candidateImage': RC12_BASELINE_IMAGE, 'fallbackImage': RC11_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '47690073169'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    require_rc11_terminal_packages(prepared)
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC12_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC11_PIN['commit'],
                                    'archiveSha256': RC11_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC12_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC11_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC11_PIN['commit'], 'baseImage': RC12_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC12_BASELINE_IMAGE, pilotGeneration=RC12_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def require_rc12_terminal_packages(prepared):
    """Pure terminal proof check usable by the OS-Python enrollment installer."""
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    package = prepared.get('packageQualification')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or not 18 < package['candidateLayers'] <= 22
            or package != {
                'state': 'SHALLOW_PACKAGES_OFFLINE_VERIFIED', 'candidateImage': RC13_BASELINE_IMAGE,
                'candidateCommit': RC12_PIN['commit'],
                'publicImage': 'sha256:deffb3d32847f296fa577118680bfafea7975adf92bbb5f17f0c8de543491c39',
                'publicLayers': 18, 'candidateLayers': package['candidateLayers'],
                'sdkVersion': RC11_SDK_RELEASE['version'], 'sdkSha256': RC11_SDK_RELEASE['sha256'],
                'skillVersion': RC11_SKILL_RELEASE['version'], 'skillSha256': RC11_SKILL_RELEASE['sha256'],
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC13_BASELINE_IMAGE,
                'fallbackImage': RC12_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': RC11_SKILL_RELEASE['version'],
                'fallbackVersion': RC11_SKILL_RELEASE['version'], 'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')


def rc13_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC12 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC12_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC12_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC13_BASELINE_IMAGE
            or profile.get('baseImage') != RC12_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC11_PIN['commit']
            or prepared.get('candidateCommit') != RC12_PIN['commit']
            or prepared.get('candidateImage') != RC13_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC12_BASELINE_IMAGE
            or prepared.get('generation') != RC12_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC12_GENERATION['id'], 'baselineImage': RC12_BASELINE_IMAGE,
                'candidateImage': RC13_BASELINE_IMAGE, 'fallbackImage': RC12_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '47773859121'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    require_rc12_terminal_packages(prepared)
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC13_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC12_PIN['commit'],
                                    'archiveSha256': RC12_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC13_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC12_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC12_PIN['commit'], 'baseImage': RC13_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC13_BASELINE_IMAGE, pilotGeneration=RC13_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def require_rc13_terminal_packages(prepared):
    """Pure terminal proof check usable by the OS-Python enrollment installer."""
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    package = prepared.get('packageQualification')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or not 18 < package['candidateLayers'] <= 22
            or package != {
                'state': 'SHALLOW_PACKAGES_OFFLINE_VERIFIED', 'candidateImage': RC14_BASELINE_IMAGE,
                'candidateCommit': RC13_PIN['commit'],
                'publicImage': 'sha256:5a8d92f860a21cff3fbb9a673e25ee0801c2745f146354bc2fc5d8e444e572ba',
                'publicLayers': 18, 'candidateLayers': package['candidateLayers'],
                'sdkVersion': RC11_SDK_RELEASE['version'], 'sdkSha256': RC11_SDK_RELEASE['sha256'],
                'skillVersion': RC11_SKILL_RELEASE['version'], 'skillSha256': RC11_SKILL_RELEASE['sha256'],
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC14_BASELINE_IMAGE,
                'fallbackImage': RC13_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': RC11_SKILL_RELEASE['version'],
                'fallbackVersion': RC11_SKILL_RELEASE['version'], 'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')


def rc14_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC13 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC13_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC13_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC14_BASELINE_IMAGE
            or profile.get('baseImage') != RC13_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC12_PIN['commit']
            or prepared.get('candidateCommit') != RC13_PIN['commit']
            or prepared.get('candidateImage') != RC14_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC13_BASELINE_IMAGE
            or prepared.get('generation') != RC13_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC13_GENERATION['id'], 'baselineImage': RC13_BASELINE_IMAGE,
                'candidateImage': RC14_BASELINE_IMAGE, 'fallbackImage': RC13_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '48040877173'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    require_rc13_terminal_packages(prepared)
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC14_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC13_PIN['commit'],
                                    'archiveSha256': RC13_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC14_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC13_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC13_PIN['commit'], 'baseImage': RC14_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC14_BASELINE_IMAGE, pilotGeneration=RC14_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state



def verify_rc19_source_delta(git):
    """Check exact frozen RC18-to-RC19 source scope, independent of image build."""
    baseline, candidate = RC18_PIN['commit'], RC19_PIN['commit']
    expected = [
        '.github/workflows/staging-rc18-pilot-cutover.yml',
        '.github/workflows/staging-rc18-pilot-prepare.yml',
        'CHANGELOG.md', 'VERSION', 'cogs/server_management.py',
        'docs/PERMISSIONS.md', 'docs/development/GAMERHQ_PRODUCT_ROADMAP.md',
        'docs/development/RC19_PRIVATE_SKILL_DESTINATIONS.md', 'docs/skills/web-host-api-v1.md',
        'hosts/gamerhq/skill_discord.py', 'hosts/gamerhq/skill_runtime.py',
        'hosts/gamerhq/web_api.py', 'hosts/gamerhq/web_platform.py',
        'services/skill_channels.py', 'tests/test_skill_channel_discovery.py',
        'tests/test_skill_discord_host.py', 'tests/test_web_api.py',
    ]
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != expected
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in ('requirements.txt', 'requirements.lock', 'requirements-skills.lock',
                 'pyproject.toml', 'Dockerfile', 'database', 'skill_runtime', 'skills',
                 'tools', 'bot.py', 'config.py', 'release_info.py', '.env.example',
                 'data/games_seed.json', 'data/game_catalog_expansion.json'):
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')


def rc19_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC18 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC18_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC18_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC19_BASELINE_IMAGE
            or profile.get('baseImage') != RC18_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC17_PIN['commit']
            or prepared.get('candidateCommit') != RC18_PIN['commit']
            or prepared.get('candidateImage') != RC19_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC18_BASELINE_IMAGE
            or prepared.get('generation') != RC18_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC18_GENERATION['id'], 'baselineImage': RC18_BASELINE_IMAGE,
                'candidateImage': RC19_BASELINE_IMAGE, 'fallbackImage': RC18_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '48510486875'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or package['candidateLayers'] != 21
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC18_PAIR_VERIFIED', 'candidateImage': RC19_BASELINE_IMAGE,
                'candidateCommit': RC18_PIN['commit'], 'fallbackImage': RC18_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': RC11_SDK_RELEASE['version'],
                'sdkSha256': RC11_SDK_RELEASE['sha256'], 'candidateVersion': '0.1.5',
                'fallbackVersion': '0.1.5',
                'skillSha256': 'ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49',
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC19_BASELINE_IMAGE,
                'fallbackImage': RC18_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.5', 'fallbackVersion': '0.1.5',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC19_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC18_PIN['commit'],
                                    'archiveSha256': RC18_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC19_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC18_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC18_PIN['commit'], 'baseImage': RC19_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC19_BASELINE_IMAGE, pilotGeneration=RC19_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state



def rc20_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC19 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC19_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC19_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC20_BASELINE_IMAGE
            or profile.get('baseImage') != RC19_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC18_PIN['commit']
            or prepared.get('candidateCommit') != RC19_PIN['commit']
            or prepared.get('candidateImage') != RC20_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC19_BASELINE_IMAGE
            or prepared.get('generation') != RC19_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC19_GENERATION['id'], 'baselineImage': RC19_BASELINE_IMAGE,
                'candidateImage': RC20_BASELINE_IMAGE, 'fallbackImage': RC19_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '48550679978'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or package['candidateLayers'] != 21
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC19_PAIR_VERIFIED', 'candidateImage': RC20_BASELINE_IMAGE,
                'candidateCommit': RC19_PIN['commit'], 'fallbackImage': RC19_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': RC11_SDK_RELEASE['version'],
                'sdkSha256': RC11_SDK_RELEASE['sha256'], 'candidateVersion': '0.1.5',
                'fallbackVersion': '0.1.5',
                'skillSha256': 'ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49',
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC20_BASELINE_IMAGE,
                'fallbackImage': RC19_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.5', 'fallbackVersion': '0.1.5',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC20_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC19_PIN['commit'],
                                    'archiveSha256': RC19_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC20_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC19_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC19_PIN['commit'], 'baseImage': RC20_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC20_BASELINE_IMAGE, pilotGeneration=RC20_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state



def rc18_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC17 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC17_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC17_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC18_BASELINE_IMAGE
            or profile.get('baseImage') != RC17_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC16_PIN['commit']
            or prepared.get('candidateCommit') != RC17_PIN['commit']
            or prepared.get('candidateImage') != RC18_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC17_BASELINE_IMAGE
            or prepared.get('generation') != RC17_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC17_GENERATION['id'], 'baselineImage': RC17_BASELINE_IMAGE,
                'candidateImage': RC18_BASELINE_IMAGE, 'fallbackImage': RC17_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '48373138847'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or package['candidateLayers'] != 21
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC17_PAIR_VERIFIED', 'candidateImage': RC18_BASELINE_IMAGE,
                'candidateCommit': RC17_PIN['commit'], 'fallbackImage': RC17_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': RC11_SDK_RELEASE['version'],
                'sdkSha256': RC11_SDK_RELEASE['sha256'], 'candidateVersion': '0.1.5',
                'fallbackVersion': '0.1.5',
                'skillSha256': 'ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49',
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC18_BASELINE_IMAGE,
                'fallbackImage': RC17_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.5', 'fallbackVersion': '0.1.5',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC18_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC17_PIN['commit'],
                                    'archiveSha256': RC17_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC18_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC17_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC17_PIN['commit'], 'baseImage': RC18_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC18_BASELINE_IMAGE, pilotGeneration=RC18_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state



def rc17_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC16 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC16_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC16_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC17_BASELINE_IMAGE
            or profile.get('baseImage') != RC16_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC15_PIN['commit']
            or prepared.get('candidateCommit') != RC16_PIN['commit']
            or prepared.get('candidateImage') != RC17_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC16_BASELINE_IMAGE
            or prepared.get('generation') != RC16_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC16_GENERATION['id'], 'baselineImage': RC16_BASELINE_IMAGE,
                'candidateImage': RC17_BASELINE_IMAGE, 'fallbackImage': RC16_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '48338555906'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or package['candidateLayers'] != 21
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC16_PAIR_VERIFIED', 'candidateImage': RC17_BASELINE_IMAGE,
                'candidateCommit': RC16_PIN['commit'], 'fallbackImage': RC16_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': RC11_SDK_RELEASE['version'],
                'sdkSha256': RC11_SDK_RELEASE['sha256'], 'candidateVersion': '0.1.5',
                'fallbackVersion': '0.1.5',
                'skillSha256': 'ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49',
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC17_BASELINE_IMAGE,
                'fallbackImage': RC16_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.5', 'fallbackVersion': '0.1.5',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC17_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC16_PIN['commit'],
                                    'archiveSha256': RC16_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC17_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC16_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC16_PIN['commit'], 'baseImage': RC17_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC17_BASELINE_IMAGE, pilotGeneration=RC17_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state



def rc16_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC15 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC15_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC15_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC16_BASELINE_IMAGE
            or profile.get('baseImage') != RC15_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC14_PIN['commit']
            or prepared.get('candidateCommit') != RC15_PIN['commit']
            or prepared.get('candidateImage') != RC16_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC15_BASELINE_IMAGE
            or prepared.get('generation') != RC15_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC15_GENERATION['id'], 'baselineImage': RC15_BASELINE_IMAGE,
                'candidateImage': RC16_BASELINE_IMAGE, 'fallbackImage': RC15_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '48306916527'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or package['candidateLayers'] != 19
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC15_PAIR_VERIFIED', 'candidateImage': RC16_BASELINE_IMAGE,
                'candidateCommit': RC15_PIN['commit'], 'fallbackImage': RC15_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': RC11_SDK_RELEASE['version'],
                'sdkSha256': RC11_SDK_RELEASE['sha256'], 'candidateVersion': '0.1.5',
                'fallbackVersion': '0.1.5',
                'skillSha256': 'ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49',
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC16_BASELINE_IMAGE,
                'fallbackImage': RC15_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.5', 'fallbackVersion': '0.1.5',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC16_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC15_PIN['commit'],
                                    'archiveSha256': RC15_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC16_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC15_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC15_PIN['commit'], 'baseImage': RC16_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC16_BASELINE_IMAGE, pilotGeneration=RC16_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state



def rc15_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC14 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC14_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC14_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC15_BASELINE_IMAGE
            or profile.get('baseImage') != RC14_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC13_PIN['commit']
            or prepared.get('candidateCommit') != RC14_PIN['commit']
            or prepared.get('candidateImage') != RC15_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC14_BASELINE_IMAGE
            or prepared.get('generation') != RC14_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC14_GENERATION['id'], 'baselineImage': RC14_BASELINE_IMAGE,
                'candidateImage': RC15_BASELINE_IMAGE, 'fallbackImage': RC14_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != '48126553150'
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or not 19 <= package['candidateLayers'] <= 22
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC14_PAIR_VERIFIED', 'candidateImage': RC15_BASELINE_IMAGE,
                'candidateCommit': RC14_PIN['commit'], 'fallbackImage': RC14_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': RC11_SDK_RELEASE['version'],
                'sdkSha256': RC11_SDK_RELEASE['sha256'], 'candidateVersion': '0.1.5',
                'fallbackVersion': '0.1.4',
                'skillSha256': 'ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49',
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC15_BASELINE_IMAGE,
                'fallbackImage': RC14_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.5', 'fallbackVersion': '0.1.4',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC15_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC14_PIN['commit'],
                                    'archiveSha256': RC14_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC15_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC14_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC14_PIN['commit'], 'baseImage': RC15_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC15_BASELINE_IMAGE, pilotGeneration=RC15_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state



def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def transition(plan, read, write, *, checkpoint=lambda _: None):
    """Resume a sealed root-owned transition; never overwrite unknown content.

    `read` rejects symlinks, wrong ownership/mode and oversized files. `write`
    atomically fsyncs with the existing owner/mode and SELinux label. The plan
    is immutable and persisted before any writes. The launcher fails closed
    while its marker is PREPARED. Callers re-prove live health on every retry.
    """
    for item in plan['files']:
        current = read(item['name'])
        before, after = bytes.fromhex(item['before']), bytes.fromhex(item['after'])
        if current not in (before, after):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
    for item in plan['files']:
        after = bytes.fromhex(item['after'])
        if read(item['name']) != after:
            write(item['name'], after)
        checkpoint(item['name'])
    if any(read(item['name']) != bytes.fromhex(item['after']) for item in plan['files']):
        raise Denied('RECOVERY_REQUIRES_OWNER')
    return hashlib.sha256(encode(plan)).hexdigest()


def verify_rc20_source_delta(git):
    """Verify exact RC19 application to RC20 scope, including the two prior workflow registrations."""
    baseline, candidate = RC19_PIN['commit'], RC20_PIN['commit']
    expected = [
        '.github/workflows/staging-rc19-pilot-cutover.yml',
        '.github/workflows/staging-rc19-pilot-prepare.yml',
        'CHANGELOG.md',
        'VERSION',
        'cogs/event_applications.py',
        'cogs/event_attendance.py',
        'cogs/event_editor.py',
        'cogs/event_manager.py',
        'cogs/event_navigation.py',
        'cogs/managed_messages.py',
        'docs/MANAGED_MESSAGES.md',
        'docs/PERMISSIONS.md',
        'docs/development/GAMERHQ_PRODUCT_ROADMAP.md',
        'docs/development/MANAGED_RULES_PHASE_2.md',
        'docs/development/RC20_RELEASE_SNAPSHOT.md',
        'docs/skills/event-manager-applications-host-handoff.md',
        'hosts/gamerhq/web_platform.py',
        'services/managed_content_pack.py',
        'services/managed_message_service.py',
        'services/managed_rules.py',
        'services/message_reconciliation.py',
        'services/public_event_cards.py',
        'services/server_operations.py',
        'services/server_templates.py',
        'tests/test_event_applications_host.py',
        'tests/test_managed_rules.py',
        'tests/test_public_event_cards.py',
        'tests/test_server_operations.py',
    ]
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != expected
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in ('requirements.txt', 'requirements.lock', 'requirements-skills.lock',
                 'pyproject.toml', 'Dockerfile', 'database', 'skill_runtime', 'skills',
                 'tools', 'bot.py', 'config.py', 'release_info.py', '.env.example',
                 'data/games_seed.json', 'data/game_catalog_expansion.json'):
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')

# RC21 reviewed identities; actual enrollment and activation remain owner-controlled.
RC21_BASELINE_IMAGE = 'sha256:ce44137209db3d4789f1b4d57c4f0efc03bf2a74d4e29fab6440da95e7a9ae7a'
RC21_PIN = {'commit': 'f4bedf775716601a373260da0201df489743e4a6',
            'archiveSha256': 'ad6720d06aead0da9c25660f69f2ee57b1179ffff462bcbb8895346071293e1d',
            'ciRun': '48636793624'}
RC21_GENERATION = {'id': 'active-pilot-rc21-v20', 'baselineCommit': RC20_PIN['commit'],
                   'baselineImage': RC21_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC20_GENERATION['id']}
RC21_PREDECESSOR_ACTIVATION_RUN = '48597544776'

RC21_SOURCE_PATHS = (
    ".github/workflows/staging-rc20-pilot-cutover.yml",
    ".github/workflows/staging-rc20-pilot-prepare.yml",
    ".github/workflows/tests.yml",
    "CHANGELOG.md",
    "VERSION",
    "cogs/event_editor.py",
    "cogs/event_manager.py",
    "cogs/event_navigation.py",
    "cogs/event_official.py",
    "cogs/tickets.py",
    "docs/PERMISSIONS.md",
    "docs/development/GAMERHQ_PRODUCT_ROADMAP.md",
    "docs/development/PHASE_4_COMMUNITY_TEAM.md",
    "docs/development/RC21_RELEASE_SNAPSHOT.md",
    "docs/skills/authoring-contract.md",
    "hosts/gamerhq/management_actor_authority.py",
    "hosts/gamerhq/skill_runtime.py",
    "hosts/gamerhq/web_platform.py",
    "pyproject.toml",
    "services/managed_content_pack.py",
    "services/managed_message_service.py",
    "services/message_reconciliation.py",
    "services/onboarding_service.py",
    "services/public_event_cards.py",
    "services/server_operations.py",
    "services/server_templates.py",
    "services/team_recruitment_board.py",
    "services/team_recruitment_decisions.py",
    "services/team_recruitment_roles.py",
    "services/ticket_service.py",
    "skill_runtime/__init__.py",
    "skill_runtime/contracts/__init__.py",
    "skill_runtime/contracts/context.py",
    "tests/test_management_actor_authority.py",
    "tests/test_official_event_ui.py",
    "tests/test_public_event_cards.py",
    "tests/test_skill_sdk_packaging.py",
    "tests/test_tickets.py",
)
RC21_PROTECTED_SOURCE_PATHS = (
    'requirements.txt', 'requirements.lock', 'requirements-skills.lock',
    'Dockerfile', 'database', 'skills', 'tools', 'bot.py', 'config.py',
    'release_info.py', '.env.example', 'data/games_seed.json', 'data/game_catalog_expansion.json',
)


def verify_rc21_source_delta(git):
    """Allow only the reviewed immutable RC20-to-RC21 source delta."""
    baseline, candidate = RC20_PIN['commit'], RC21_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC21_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC21_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')

def rc21_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC20 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC20_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC20_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC21_BASELINE_IMAGE
            or profile.get('baseImage') != RC20_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC19_PIN['commit']
            or prepared.get('candidateCommit') != RC20_PIN['commit']
            or prepared.get('candidateImage') != RC21_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC20_BASELINE_IMAGE
            or prepared.get('generation') != RC20_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC20_GENERATION['id'], 'baselineImage': RC20_BASELINE_IMAGE,
                'candidateImage': RC21_BASELINE_IMAGE, 'fallbackImage': RC20_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC21_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or package['candidateLayers'] != 21
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC20_PAIR_VERIFIED', 'candidateImage': RC21_BASELINE_IMAGE,
                'candidateCommit': RC20_PIN['commit'], 'fallbackImage': RC20_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': RC11_SDK_RELEASE['version'],
                'sdkSha256': RC11_SDK_RELEASE['sha256'], 'candidateVersion': '0.1.6',
                'fallbackVersion': '0.1.5',
                'skillSha256': 'd4691fb25764a276d9fda98e125baab32ffbacc530485d93890a638bb7b02049',
                'fallbackSkillSha256': 'ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49',
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC21_BASELINE_IMAGE,
                'fallbackImage': RC20_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.6', 'fallbackVersion': '0.1.5',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC21_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC20_PIN['commit'],
                                    'archiveSha256': RC20_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC21_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC20_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC20_PIN['commit'], 'baseImage': RC21_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC21_BASELINE_IMAGE, pilotGeneration=RC21_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def is_rc21_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC21_GENERATION


# RC22 reviewed identities; actual enrollment and activation remain owner-controlled.
RC22_BASELINE_IMAGE = 'sha256:eec44fa7ae1ebf94f5da2d9910577a1376a6faa7b8444139193fba118b12933b'
RC22_PIN = {'commit': '4019a5aee53d57f160d27424234389fc89c4aee1',
            'archiveSha256': '3b3348ba2c9dfa3718caa708019ae1740680d464f9aab63df7284c49b77aa88c',
            'ciRun': '48770050637'}
RC22_GENERATION = {'id': 'active-pilot-rc22-v21', 'baselineCommit': RC21_PIN['commit'],
                   'baselineImage': RC22_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC21_GENERATION['id']}
RC22_PREDECESSOR_ACTIVATION_RUN = '48655409177'

RC22_SOURCE_PATHS = (
    "AGENTS.md",
    "CHANGELOG.md",
    "VERSION",
    "cogs/tickets.py",
    "docs/development/GAMERHQ_PRODUCT_ROADMAP.md",
    "docs/development/LAUNCH_INCIDENT_LEARNING.md",
    "docs/development/MULTI_AGENT_WORKFLOW.md",
    "docs/development/RC22_RELEASE_SNAPSHOT.md",
    "docs/skills/progression-team-role-rc22-qualification.md",
    "hosts/gamerhq/skill_discord.py",
    "hosts/gamerhq/skill_runtime.py",
    "services/onboarding_service.py",
    "services/progression_team_role_guard.py",
    "services/team_recruitment_roles.py",
    "tests/test_rc22_progression_role_pair.py",
    "tests/test_skill_discord_host.py",
    "tests/test_tickets.py",
)
RC22_PROTECTED_SOURCE_PATHS = (
    'requirements.txt', 'requirements.lock', 'requirements-skills.lock',
    'Dockerfile', 'database', 'skills', 'tools', 'skill_runtime', 'pyproject.toml', 'bot.py', 'config.py',
    'release_info.py', '.env.example', 'data/games_seed.json', 'data/game_catalog_expansion.json',
)


def verify_rc22_source_delta(git):
    """Allow only the reviewed immutable RC21-to-RC22 source delta."""
    baseline, candidate = RC21_PIN['commit'], RC22_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC22_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC22_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')

def rc22_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC21 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC21_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC21_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC22_BASELINE_IMAGE
            or profile.get('baseImage') != RC21_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC20_PIN['commit']
            or prepared.get('candidateCommit') != RC21_PIN['commit']
            or prepared.get('candidateImage') != RC22_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC21_BASELINE_IMAGE
            or prepared.get('generation') != RC21_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC21_GENERATION['id'], 'baselineImage': RC21_BASELINE_IMAGE,
                'candidateImage': RC22_BASELINE_IMAGE, 'fallbackImage': RC21_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC22_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or package['candidateLayers'] != 21
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC21_PAIR_VERIFIED', 'candidateImage': RC22_BASELINE_IMAGE,
                'candidateCommit': RC21_PIN['commit'], 'fallbackImage': RC21_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': '0.3.3',
                'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
                'fallbackSdkVersion': '0.3.2',
                'fallbackSdkSha256': RC11_SDK_RELEASE['sha256'], 'candidateVersion': '0.1.7',
                'fallbackVersion': '0.1.6',
                'skillSha256': '88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45',
                'fallbackSkillSha256': 'd4691fb25764a276d9fda98e125baab32ffbacc530485d93890a638bb7b02049',
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC22_BASELINE_IMAGE,
                'fallbackImage': RC21_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.7', 'fallbackVersion': '0.1.6',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC22_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC21_PIN['commit'],
                                    'archiveSha256': RC21_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC22_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC21_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC21_PIN['commit'], 'baseImage': RC22_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC22_BASELINE_IMAGE, pilotGeneration=RC22_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def is_rc22_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC22_GENERATION


# RC23 reviewed identities; actual enrollment and activation remain owner-controlled.
RC23_BASELINE_IMAGE = 'sha256:162904e0bad71bca6bf5adf7d398c9b41ca68a9a33619f773c85e859deb882c4'
RC23_PIN = {'commit': '14682382b161ca7f7cb8a83ffd5871c949fb1c2b',
            'archiveSha256': '98979501911cb78b94295d114a8ca3ca3c17e8e7ce527963feed2df1a8bdb437',
            'ciRun': '48789686976'}
RC23_GENERATION = {'id': 'active-pilot-rc23-v22', 'baselineCommit': RC22_PIN['commit'],
                   'baselineImage': RC23_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC22_GENERATION['id']}
RC23_PREDECESSOR_ACTIVATION_RUN = '48779594955'

RC23_SOURCE_PATHS = (
    ".github/workflows/staging-rc21-pilot-cutover.yml",
    ".github/workflows/staging-rc21-pilot-prepare.yml",
    ".github/workflows/staging-rc22-pilot-cutover.yml",
    ".github/workflows/staging-rc22-pilot-prepare.yml",
    "CHANGELOG.md",
    "VERSION",
    "docs/development/GAMERHQ_PRODUCT_ROADMAP.md",
    "docs/development/LAUNCH_INCIDENT_LEARNING.md",
    "docs/development/RC23_RELEASE_SNAPSHOT.md",
    "services/skill_channels.py",
    "tests/test_skill_channel_discovery.py",
)
RC23_PROTECTED_SOURCE_PATHS = (
    'requirements.txt', 'requirements.lock', 'requirements-skills.lock',
    'Dockerfile', 'database', 'skills', 'tools', 'skill_runtime', 'pyproject.toml', 'bot.py', 'config.py',
    'release_info.py', '.env.example', 'data/games_seed.json', 'data/game_catalog_expansion.json',
)


def verify_rc23_source_delta(git):
    """Allow only the reviewed immutable RC22-to-RC23 source delta."""
    baseline, candidate = RC22_PIN['commit'], RC23_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC23_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC23_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')

def rc23_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC22 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC22_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC22_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC23_BASELINE_IMAGE
            or profile.get('baseImage') != RC22_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC21_PIN['commit']
            or prepared.get('candidateCommit') != RC22_PIN['commit']
            or prepared.get('candidateImage') != RC23_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC22_BASELINE_IMAGE
            or prepared.get('generation') != RC22_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC22_GENERATION['id'], 'baselineImage': RC22_BASELINE_IMAGE,
                'candidateImage': RC23_BASELINE_IMAGE, 'fallbackImage': RC22_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC23_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or package['candidateLayers'] != 21
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC22_PAIR_VERIFIED', 'candidateImage': RC23_BASELINE_IMAGE,
                'candidateCommit': RC22_PIN['commit'], 'fallbackImage': RC22_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': '0.3.3',
                'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
                'fallbackSdkVersion': '0.3.3',
                'fallbackSdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57', 'candidateVersion': '0.1.7',
                'fallbackVersion': '0.1.7',
                'skillSha256': '88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45',
                'fallbackSkillSha256': '88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45',
                'progressionVersion': '0.2.0', 'progressionPayloadUnchanged': True,
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC23_BASELINE_IMAGE,
                'fallbackImage': RC22_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.7', 'fallbackVersion': '0.1.7',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC23_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC22_PIN['commit'],
                                    'archiveSha256': RC22_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC23_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC22_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC22_PIN['commit'], 'baseImage': RC23_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC23_BASELINE_IMAGE, pilotGeneration=RC23_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def is_rc23_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC23_GENERATION


# RC24 reviewed identities; actual enrollment and activation remain owner-controlled.
RC24_BASELINE_IMAGE = 'sha256:2ee6a0335677b52a56c2998ccc8e4b04c280da99a707d705a5d72f6bf4d52e8e'
RC24_PIN = {'commit': 'f5390dd15784a204049ec6a25b9f60001fc23a08',
            'archiveSha256': 'baee7aaa9aa8bc0e6fed63606df67419ef091749d016375e90c526265d4c4ebd',
            'ciRun': '48831011560'}
RC24_GENERATION = {'id': 'active-pilot-rc24-v23', 'baselineCommit': RC23_PIN['commit'],
                   'baselineImage': RC24_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC23_GENERATION['id']}
RC24_PREDECESSOR_ACTIVATION_RUN = '48808319539'

RC24_SOURCE_PATHS = (
    ".github/workflows/staging-rc23-pilot-cutover.yml",
    ".github/workflows/staging-rc23-pilot-prepare.yml",
    "CHANGELOG.md",
    "VERSION",
    "docs/development/GAMERHQ_PRODUCT_ROADMAP.md",
    "docs/development/LAUNCH_INCIDENT_LEARNING.md",
    "docs/development/RC24_RELEASE_SNAPSHOT.md",
    "services/team_recruitment_roles.py",
    "tests/test_recruitment_role_inventory.py",
)
RC24_PROTECTED_SOURCE_PATHS = (
    'requirements.txt', 'requirements.lock', 'requirements-skills.lock',
    'Dockerfile', 'database', 'skills', 'tools', 'skill_runtime', 'pyproject.toml', 'bot.py', 'config.py',
    'release_info.py', '.env.example', 'data/games_seed.json', 'data/game_catalog_expansion.json',
)


def verify_rc24_source_delta(git):
    """Allow only the reviewed immutable RC23-to-RC24 source delta."""
    baseline, candidate = RC23_PIN['commit'], RC24_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC24_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC24_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')

def rc24_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC23 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC23_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC23_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC24_BASELINE_IMAGE
            or profile.get('baseImage') != RC23_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC22_PIN['commit']
            or prepared.get('candidateCommit') != RC23_PIN['commit']
            or prepared.get('candidateImage') != RC24_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC23_BASELINE_IMAGE
            or prepared.get('generation') != RC23_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC23_GENERATION['id'], 'baselineImage': RC23_BASELINE_IMAGE,
                'candidateImage': RC24_BASELINE_IMAGE, 'fallbackImage': RC23_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC24_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or package['candidateLayers'] != 21
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC23_PAIR_VERIFIED', 'candidateImage': RC24_BASELINE_IMAGE,
                'candidateCommit': RC23_PIN['commit'], 'fallbackImage': RC23_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': '0.3.3',
                'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
                'fallbackSdkVersion': '0.3.3',
                'fallbackSdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57', 'candidateVersion': '0.1.7',
                'fallbackVersion': '0.1.7',
                'skillSha256': '88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45',
                'fallbackSkillSha256': '88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45',
                'progressionVersion': '0.2.0', 'progressionPayloadUnchanged': True,
                'gatewayStarted': False, 'activationAuthorized': False}
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC24_BASELINE_IMAGE,
                'fallbackImage': RC23_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.7', 'fallbackVersion': '0.1.7',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC24_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC23_PIN['commit'],
                                    'archiveSha256': RC23_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC24_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC23_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC23_PIN['commit'], 'baseImage': RC24_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC24_BASELINE_IMAGE, pilotGeneration=RC24_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def is_rc24_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC24_GENERATION


# RC25 reviewed identities; actual enrollment and activation remain owner-controlled.
RC25_BASELINE_IMAGE = 'sha256:be08f3cb7796c2abefa7c823f0d3e7a1300d95f1cd3c1876628123afb07e5f81'
RC25_PIN = {'commit': 'fbce14385ac3c88399fa4b47016057ed0498c2b2',
            'archiveSha256': '0d1a240c41944137cd124ce267c3dfd89cb6d14b777a7ee30759d6fb2f8267ae',
            'ciRun': '48888240139'}
RC25_GENERATION = {'id': 'active-pilot-rc25-v24', 'baselineCommit': RC24_PIN['commit'],
                   'baselineImage': RC25_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC24_GENERATION['id']}
RC25_PREDECESSOR_ACTIVATION_RUN = '48848254671'

RC25_SOURCE_PATHS = (
    ".github/workflows/staging-rc24-pilot-cutover.yml",
    ".github/workflows/staging-rc24-pilot-prepare.yml",
    "CHANGELOG.md",
    "VERSION",
    "cogs/event_completion.py",
    "cogs/event_manager.py",
    "cogs/event_navigation.py",
    "cogs/profile.py",
    "cogs/progression_activity.py",
    "cogs/progression_admin.py",
    "cogs/server_management.py",
    "docs/skills/progression-phase5-host-handoff.md",
    "hosts/gamerhq/skill_discord.py",
    "hosts/gamerhq/skill_host.py",
    "hosts/gamerhq/web_platform.py",
    "requirements-skills.lock",
    "services/progression_completion.py",
    "services/progression_event_awards.py",
    "services/progression_member_ui.py",
    "services/progression_role_policy.py",
    "services/progression_voice.py",
    "tests/test_progression_activity.py",
    "tests/test_progression_admin.py",
    "tests/test_progression_audit.py",
    "tests/test_progression_completion_bridge.py",
    "tests/test_progression_event_awards.py",
    "tests/test_progression_event_completion.py",
    "tests/test_progression_extraction_readiness.py",
    "tests/test_progression_member_ui.py",
    "tests/test_progression_voice_windows.py",
    "tests/test_qualify_shallow_host.py",
    "tests/test_rc22_progression_role_pair.py",
    "tests/test_skill_deployment.py",
    "tests/test_skill_discord_host.py",
    "tools/qualify_shallow_host.py",
)
# The reviewed XP lock and shallow qualifier are the only exceptions to the
# otherwise immutable dependency, runtime, database and tool boundaries.
RC25_PROTECTED_SOURCE_PATHS = (
    'requirements.txt', 'requirements.lock', 'Dockerfile', 'database', 'skills',
    'skill_runtime', 'pyproject.toml', 'bot.py', 'config.py', 'release_info.py',
    '.env.example', 'data/games_seed.json', 'data/game_catalog_expansion.json',
)


def verify_rc25_source_delta(git):
    """Allow only the reviewed immutable RC24-to-RC25 source delta."""
    baseline, candidate = RC24_PIN['commit'], RC25_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC25_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC25_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')

def rc25_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC24 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC24_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC24_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC25_BASELINE_IMAGE
            or profile.get('baseImage') != RC24_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC23_PIN['commit']
            or prepared.get('candidateCommit') != RC24_PIN['commit']
            or prepared.get('candidateImage') != RC25_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC24_BASELINE_IMAGE
            or prepared.get('generation') != RC24_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC24_GENERATION['id'], 'baselineImage': RC24_BASELINE_IMAGE,
                'candidateImage': RC25_BASELINE_IMAGE, 'fallbackImage': RC24_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC25_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Require the old generation's full package and restore evidence, not just
    # a terminal journal string. Existing private package descriptors remain immutable.
    # Pure root-side proof check: never import the application or private Skills here.
    package = prepared.get('packageQualification')
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    if (not isinstance(package, dict) or type(package.get('candidateLayers')) is not int
            or package['candidateLayers'] != 21
            or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or package != {'state': 'RC24_PAIR_VERIFIED', 'candidateImage': RC25_BASELINE_IMAGE,
                'candidateCommit': RC24_PIN['commit'], 'fallbackImage': RC24_BASELINE_IMAGE,
                'candidateLayers': package['candidateLayers'], 'sdkVersion': '0.3.3',
                'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
                'fallbackSdkVersion': '0.3.3',
                'fallbackSdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57', 'candidateVersion': '0.1.7',
                'fallbackVersion': '0.1.7',
                'skillSha256': '88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45',
                'fallbackSkillSha256': '88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45',
                'progressionVersion': '0.2.0', 'progressionPayloadUnchanged': True,
                'gatewayStarted': False, 'activationAuthorized': False}
            or package.get('progressionPayloadUnchanged') is not True
            or package.get('gatewayStarted') is not False or package.get('activationAuthorized') is not False
            or not isinstance(prepared.get('restoreStartupRehearsal'), dict)
            or prepared['restoreStartupRehearsal'].get('gatewayStarted') is not False
            or prepared['restoreStartupRehearsal'].get('schedulerStarted') is not False
            or type(prepared['restoreStartupRehearsal'].get('tenantCount')) is not int
            or prepared.get('restoreStartupRehearsal') != {
                'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': RC25_BASELINE_IMAGE,
                'fallbackImage': RC24_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
                'tenantCount': 2, 'candidateVersion': '0.1.7', 'fallbackVersion': '0.1.7',
                'gatewayStarted': False, 'schedulerStarted': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC25_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC24_PIN['commit'],
                                    'archiveSha256': RC24_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC25_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC24_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC24_PIN['commit'], 'baseImage': RC25_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC25_BASELINE_IMAGE, pilotGeneration=RC25_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


def is_rc25_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC25_GENERATION


# RC26 exact reviewed identities; enrollment and activation require separate approval.
RC26_BASELINE_IMAGE = 'sha256:7a0ba9a96831ae34edf9ac6523ba9dbae761c85ec6b30e1be87d0562e087e4ce'
RC26_PIN = {'commit': 'f90e9542f3a3da74f6467a06abc5af64c0afc617',
            'archiveSha256': '694b371934c48333b5818b734d7e314c28ec8ec71ce3157bac24a0a196979598',
            'ciRun': '48959164957'}
RC26_GENERATION = {'id': 'active-pilot-rc26-v25', 'baselineCommit': RC25_PIN['commit'],
                   'baselineImage': RC26_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC25_GENERATION['id']}
RC26_PREDECESSOR_ACTIVATION_RUN = '48900664213'

RC26_SOURCE_PATHS = (
    "CHANGELOG.md",
    "VERSION",
    "cogs/event_attendance.py",
    "cogs/event_editor.py",
    "cogs/event_manager.py",
    "cogs/event_navigation.py",
    "cogs/lobby_admin.py",
    "cogs/lobby_moderation.py",
    "cogs/profile.py",
    "docs/LOBBY_ADMIN.md",
    "docs/development/EVENT_EXPERIENCE_PATCH_503.md",
    "docs/development/GAMERHQ_PRODUCT_ROADMAP.md",
    "hosts/gamerhq/event_voice_observations.py",
    "hosts/gamerhq/management_actor_authority.py",
    "hosts/gamerhq/skill_resources.py",
    "hosts/gamerhq/skill_runtime.py",
    "hosts/gamerhq/web_platform.py",
    "services/event_reminders.py",
    "tests/test_event_applications_host.py",
    "tests/test_event_invitation_continuation.py",
    "tests/test_event_reminders.py",
    "tests/test_event_skill_discord.py",
    "tests/test_event_voice_observations.py",
    "tests/test_lobby_moderation_host.py",
    "tests/test_management_actor_authority.py",
    "tests/test_profile_privacy.py",
    "tests/test_skill_managed_resources.py",
)
RC26_PROTECTED_SOURCE_PATHS = (
    'requirements.txt', 'requirements.lock', 'requirements-skills.lock', 'Dockerfile',
    'database', 'skills', 'skill_runtime', 'pyproject.toml', 'bot.py', 'config.py',
    'release_info.py', '.env.example', 'data/games_seed.json', 'data/game_catalog_expansion.json',
    'tools', '.github/workflows',
)


def verify_rc26_source_delta(git):
    """Allow only the reviewed immutable RC25-to-RC26 application delta."""
    baseline, candidate = RC25_PIN['commit'], RC26_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC26_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC26_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')


def is_rc26_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC26_GENERATION


def rc26_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC25 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC25_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC25_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC26_BASELINE_IMAGE
            or profile.get('baseImage') != RC25_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC24_PIN['commit']
            or prepared.get('candidateCommit') != RC25_PIN['commit']
            or prepared.get('candidateImage') != RC26_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC25_BASELINE_IMAGE
            or prepared.get('generation') != RC25_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC25_GENERATION['id'], 'baselineImage': RC25_BASELINE_IMAGE,
                'candidateImage': RC26_BASELINE_IMAGE, 'fallbackImage': RC25_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC26_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Root-side checks use only immutable primitive values, not application imports.
    package = prepared.get('packageQualification')
    preview = prepared.get('preview')
    receipt = preview.get('backupReceiptSha256') if isinstance(preview, dict) else None
    expected_package = {
        'state': 'RC25_PAIR_VERIFIED', 'candidateImage': RC26_BASELINE_IMAGE,
        'fallbackImage': RC25_BASELINE_IMAGE, 'candidateCommit': RC25_PIN['commit'],
        'candidateLayers': 21, 'sdkVersion': '0.3.3',
        'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'fallbackSdkVersion': '0.3.3',
        'fallbackSdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'candidateVersion': '0.1.8', 'fallbackVersion': '0.1.7',
        'skillSha256': 'c88906344401d582e903f6900782cd90983a19629d0234328af05c6f58e0b7b7',
        'fallbackSkillSha256': '88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45',
        'progressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.2.0',
        'progressionSha256': 'e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d',
        'progressionPublicPayloadPreserved': True, 'expectedSkillInventoryDelta': True,
        'gatewayStarted': False, 'activationAuthorized': False}
    expected_restore = {
        'state': 'DUAL_TENANT_PHASE5_RESTORE_PASS', 'candidateImage': RC26_BASELINE_IMAGE,
        'fallbackImage': RC25_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
        'tenantCount': 2, 'candidateVersion': '0.1.8', 'fallbackVersion': '0.1.7',
        'candidateProgressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.2.0',
        'progressionStatePreserved': True, 'gatewayStarted': False, 'schedulerStarted': False}
    restore = prepared.get('restoreStartupRehearsal')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or not isinstance(package, dict) or package != expected_package
            or not isinstance(restore, dict) or restore != expected_restore
            or any(type(package[key]) is not type(value) for key, value in expected_package.items())
            or any(type(restore[key]) is not type(value) for key, value in expected_restore.items())):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC26_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC25_PIN['commit'],
                                    'archiveSha256': RC25_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC26_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC25_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC25_PIN['commit'], 'baseImage': RC26_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC26_BASELINE_IMAGE, pilotGeneration=RC26_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state



# RC27 exact correction candidate. Separate enrollment and activation gates.
RC27_BASELINE_IMAGE = 'sha256:c04dadeb2b324415c6e97cbe3af30c89a77ec71494faa46c90a6ba22e785042e'
RC27_PIN = {'commit': '4d77c086342ebd1bd1d06f8652f0cd2572775b9f',
            'archiveSha256': 'a630c50a36a148380880a9383c37757c9de4904f95e1218d837fb2cf1efa633f',
            'ciRun': '48972344078'}
RC27_GENERATION = {'id': 'active-pilot-rc27-v26', 'baselineCommit': RC26_PIN['commit'],
                   'baselineImage': RC27_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC26_GENERATION['id']}
RC27_PREDECESSOR_ACTIVATION_RUN = '48967681421'
RC27_SOURCE_PATHS = ('CHANGELOG.md', 'VERSION', 'docs/development/GAMERHQ_PRODUCT_ROADMAP.md')
RC27_PROTECTED_SOURCE_PATHS = RC26_PROTECTED_SOURCE_PATHS + ('cogs', 'hosts', 'services', 'tests')


def verify_rc27_source_delta(git):
    """Allow only the reviewed metadata-only RC26-to-RC27 Host delta."""
    baseline, candidate = RC26_PIN['commit'], RC27_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC27_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC27_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')


def is_rc27_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC27_GENERATION


def rc27_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC26 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC26_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC26_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC27_BASELINE_IMAGE
            or profile.get('baseImage') != RC26_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC25_PIN['commit']
            or prepared.get('candidateCommit') != RC26_PIN['commit']
            or prepared.get('candidateImage') != RC27_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC26_BASELINE_IMAGE
            or prepared.get('generation') != RC26_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC26_GENERATION['id'], 'baselineImage': RC26_BASELINE_IMAGE,
                'candidateImage': RC27_BASELINE_IMAGE, 'fallbackImage': RC26_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC27_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Root-side checks use only immutable primitive values, not application imports.
    package = prepared.get('packageQualification')
    preview = prepared.get('preview')
    receipt = preview.get('backupReceiptSha256') if isinstance(preview, dict) else None
    expected_package = {
        'state': 'RC26_PAIR_VERIFIED', 'candidateImage': RC27_BASELINE_IMAGE,
        'fallbackImage': RC26_BASELINE_IMAGE, 'candidateCommit': RC26_PIN['commit'],
        'candidateLayers': 21, 'sdkVersion': '0.3.3',
        'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'fallbackSdkVersion': '0.3.3',
        'fallbackSdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'candidateVersion': '0.1.9', 'fallbackVersion': '0.1.8',
        'skillSha256': 'd3b7a9bb63b4df770062d8267b3e97e5c82c8077cfe101e1f8fc8a250333bcc6',
        'fallbackSkillSha256': 'c88906344401d582e903f6900782cd90983a19629d0234328af05c6f58e0b7b7',
        'progressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'progressionSha256': 'e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d',
        'progressionPublicPayloadPreserved': True, 'progressionFallbackPayloadPreserved': True,
        'unrelatedSkillPayloadsPreserved': True, 'expectedSkillInventoryDelta': True,
        'gatewayStarted': False, 'activationAuthorized': False}
    expected_restore = {
        'state': 'DUAL_TENANT_UPDATE2_RESTORE_PASS', 'candidateImage': RC27_BASELINE_IMAGE,
        'fallbackImage': RC26_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
        'tenantCount': 2, 'candidateVersion': '0.1.9', 'fallbackVersion': '0.1.8',
        'candidateProgressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'eventStatePreserved': True, 'progressionStatePreserved': True, 'gatewayStarted': False, 'schedulerStarted': False}
    restore = prepared.get('restoreStartupRehearsal')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or not isinstance(package, dict) or package != expected_package
            or not isinstance(restore, dict) or restore != expected_restore
            or any(type(package[key]) is not type(value) for key, value in expected_package.items())
            or any(type(restore[key]) is not type(value) for key, value in expected_restore.items())):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC27_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC26_PIN['commit'],
                                    'archiveSha256': RC26_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC27_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC26_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC26_PIN['commit'], 'baseImage': RC27_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC27_BASELINE_IMAGE, pilotGeneration=RC27_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


# RC28 exact correction candidate. Separate enrollment and activation gates.
RC28_BASELINE_IMAGE = 'sha256:89db3dc59f31d1d4ba9136d785c4fa9ee862c2e2a138178fb8379739b4b80c19'
RC28_PIN = {'commit': '3ecc098ea77df43877cc94308e2ba596e3d5b2c7',
            'archiveSha256': 'a864e7dac04790d580ca0304e78a8074ac992130ebe95491fe12dfaa4b496ccf',
            'ciRun': '48992487382'}
RC28_GENERATION = {'id': 'active-pilot-rc28-v27', 'baselineCommit': RC27_PIN['commit'],
                   'baselineImage': RC28_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC27_GENERATION['id']}
RC28_PREDECESSOR_ACTIVATION_RUN = '48984430372'
RC28_SOURCE_PATHS = ('CHANGELOG.md', 'VERSION', 'cogs/event_manager.py',
                     'docs/development/GAMERHQ_PRODUCT_ROADMAP.md',
                     'docs/development/LAUNCH_INCIDENT_LEARNING.md',
                     'tests/test_lobby_moderation_host.py')
RC28_PROTECTED_SOURCE_PATHS = RC26_PROTECTED_SOURCE_PATHS + ('hosts', 'services')


def verify_rc28_source_delta(git):
    """Allow only the reviewed bounded RC27-to-RC28 Host moderator restart delta."""
    baseline, candidate = RC27_PIN['commit'], RC28_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC28_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC28_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')


def is_rc28_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC28_GENERATION


def rc28_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC27 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC27_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC27_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC28_BASELINE_IMAGE
            or profile.get('baseImage') != RC27_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC26_PIN['commit']
            or prepared.get('candidateCommit') != RC27_PIN['commit']
            or prepared.get('candidateImage') != RC28_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC27_BASELINE_IMAGE
            or prepared.get('generation') != RC27_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC27_GENERATION['id'], 'baselineImage': RC27_BASELINE_IMAGE,
                'candidateImage': RC28_BASELINE_IMAGE, 'fallbackImage': RC27_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC28_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Root-side checks use only immutable primitive values, not application imports.
    package = prepared.get('packageQualification')
    preview = prepared.get('preview')
    receipt = preview.get('backupReceiptSha256') if isinstance(preview, dict) else None
    expected_package = {
        'state': 'RC27_PAIR_VERIFIED', 'candidateImage': RC28_BASELINE_IMAGE,
        'fallbackImage': RC27_BASELINE_IMAGE, 'candidateCommit': RC27_PIN['commit'],
        'candidateLayers': 21, 'sdkVersion': '0.3.3',
        'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'fallbackSdkVersion': '0.3.3',
        'fallbackSdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'candidateVersion': '0.1.10', 'fallbackVersion': '0.1.9',
        'skillSha256': '2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293',
        'fallbackSkillSha256': 'd3b7a9bb63b4df770062d8267b3e97e5c82c8077cfe101e1f8fc8a250333bcc6',
        'progressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'progressionSha256': 'e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d',
        'progressionPublicPayloadPreserved': True, 'progressionFallbackPayloadPreserved': True,
        'unrelatedSkillPayloadsPreserved': True, 'expectedSkillInventoryDelta': True,
        'gatewayStarted': False, 'activationAuthorized': False}
    expected_restore = {
        'state': 'DUAL_TENANT_UPDATE2_RESTORE_PASS', 'candidateImage': RC28_BASELINE_IMAGE,
        'fallbackImage': RC27_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
        'tenantCount': 2, 'candidateVersion': '0.1.10', 'fallbackVersion': '0.1.9',
        'candidateProgressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'eventStatePreserved': True, 'progressionStatePreserved': True, 'gatewayStarted': False, 'schedulerStarted': False}
    restore = prepared.get('restoreStartupRehearsal')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or not isinstance(package, dict) or package != expected_package
            or not isinstance(restore, dict) or restore != expected_restore
            or any(type(package[key]) is not type(value) for key, value in expected_package.items())
            or any(type(restore[key]) is not type(value) for key, value in expected_restore.items())):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC28_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC27_PIN['commit'],
                                    'archiveSha256': RC27_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC28_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC27_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC27_PIN['commit'], 'baseImage': RC28_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC28_BASELINE_IMAGE, pilotGeneration=RC28_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


# RC29 exact correction candidate. Separate enrollment and activation gates.
RC29_BASELINE_IMAGE = 'sha256:37be09a45649ae27f4942106e36c15e3fd889d71f4544382954874e655ccf255'
RC29_PIN = {'commit': 'a0b6cbca22b26045f4de15e6326aedaa02bb0ff0',
            'archiveSha256': 'cb2f6787db11aef00eb1ad49614f78c91bed187b3da24b64659430a670779dc9',
            'ciRun': '49033048537'}
RC29_GENERATION = {'id': 'active-pilot-rc29-v28', 'baselineCommit': RC28_PIN['commit'],
                   'baselineImage': RC29_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC28_GENERATION['id']}
RC29_PREDECESSOR_ACTIVATION_RUN = '49010220935'
RC29_SOURCE_PATHS = ('CHANGELOG.md', 'VERSION', 'cogs/event_manager.py',
                     'cogs/lobby_admin.py', 'cogs/lobby_moderation.py',
                     'tests/test_lobby_moderation_host.py')
RC29_PROTECTED_SOURCE_PATHS = RC28_PROTECTED_SOURCE_PATHS


def verify_rc29_source_delta(git):
    """Allow only the reviewed bounded RC28-to-RC29 Host native administrator lobby access delta."""
    baseline, candidate = RC28_PIN['commit'], RC29_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC29_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC29_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')


def is_rc29_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC29_GENERATION


def rc29_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC28 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC28_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC28_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC29_BASELINE_IMAGE
            or profile.get('baseImage') != RC28_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC27_PIN['commit']
            or prepared.get('candidateCommit') != RC28_PIN['commit']
            or prepared.get('candidateImage') != RC29_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC28_BASELINE_IMAGE
            or prepared.get('generation') != RC28_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC28_GENERATION['id'], 'baselineImage': RC28_BASELINE_IMAGE,
                'candidateImage': RC29_BASELINE_IMAGE, 'fallbackImage': RC28_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC29_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Root-side checks use only immutable primitive values, not application imports.
    package = prepared.get('packageQualification')
    preview = prepared.get('preview')
    receipt = preview.get('backupReceiptSha256') if isinstance(preview, dict) else None
    expected_package = {
        'state': 'RC28_PAIR_VERIFIED', 'candidateImage': RC29_BASELINE_IMAGE,
        'fallbackImage': RC28_BASELINE_IMAGE, 'candidateCommit': RC28_PIN['commit'],
        'candidateLayers': 21, 'sdkVersion': '0.3.3',
        'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'fallbackSdkVersion': '0.3.3',
        'fallbackSdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'candidateVersion': '0.1.10', 'fallbackVersion': '0.1.10',
        'skillSha256': '2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293',
        'fallbackSkillSha256': '2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293',
        'progressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'progressionSha256': 'e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d',
        'progressionPublicPayloadPreserved': True, 'progressionFallbackPayloadPreserved': True,
        'unrelatedSkillPayloadsPreserved': True, 'expectedSkillInventoryUnchanged': True,
        'gatewayStarted': False, 'activationAuthorized': False}
    expected_restore = {
        'state': 'DUAL_TENANT_RC28_RESTORE_PASS', 'candidateImage': RC29_BASELINE_IMAGE,
        'fallbackImage': RC28_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
        'tenantCount': 2, 'candidateVersion': '0.1.10', 'fallbackVersion': '0.1.10',
        'candidateProgressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'eventStatePreserved': True, 'progressionStatePreserved': True, 'gatewayStarted': False, 'schedulerStarted': False}
    restore = prepared.get('restoreStartupRehearsal')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or not isinstance(package, dict) or package != expected_package
            or not isinstance(restore, dict) or restore != expected_restore
            or any(type(package[key]) is not type(value) for key, value in expected_package.items())
            or any(type(restore[key]) is not type(value) for key, value in expected_restore.items())):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC29_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC28_PIN['commit'],
                                    'archiveSha256': RC28_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC29_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC28_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC28_PIN['commit'], 'baseImage': RC29_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC29_BASELINE_IMAGE, pilotGeneration=RC29_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


# RC31 exact correction candidate. Separate enrollment and activation gates.
RC31_BASELINE_IMAGE = 'sha256:2c20ed09a4c3a201e93b162cf62da5b63e6937fcd1590776dd54215bfdda9c89'
RC31_PIN = {'commit': '24cd87a970870076402d337a421e723ca6cf80b6',
            'archiveSha256': '8d885042d4e87000e5cce4ca6182adcee1cbb4a051094c7b55fe6916d58b0345',
            'ciRun': '49092273912'}
RC31_GENERATION = {'id': 'active-pilot-rc31-v29', 'baselineCommit': RC29_PIN['commit'],
                   'baselineImage': RC31_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC29_GENERATION['id']}
RC31_PREDECESSOR_ACTIVATION_RUN = '49041908444'
RC31_SOURCE_PATHS = ('CHANGELOG.md', 'VERSION', 'cogs/event_manager.py', 'cogs/lobby_admin.py',
                     'tests/test_lobby_admin.py')
RC31_PROTECTED_SOURCE_PATHS = RC29_PROTECTED_SOURCE_PATHS


def verify_rc31_source_delta(git):
    """Allow only the reviewed bounded RC29-to-RC31 Host native administrator lobby access delta."""
    baseline, candidate = RC29_PIN['commit'], RC31_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC31_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC31_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')


def is_rc31_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC31_GENERATION


def rc31_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC29 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC29_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC29_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC31_BASELINE_IMAGE
            or profile.get('baseImage') != RC29_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC28_PIN['commit']
            or prepared.get('candidateCommit') != RC29_PIN['commit']
            or prepared.get('candidateImage') != RC31_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC29_BASELINE_IMAGE
            or prepared.get('generation') != RC29_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC29_GENERATION['id'], 'baselineImage': RC29_BASELINE_IMAGE,
                'candidateImage': RC31_BASELINE_IMAGE, 'fallbackImage': RC29_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC31_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Root-side checks use only immutable primitive values, not application imports.
    package = prepared.get('packageQualification')
    preview = prepared.get('preview')
    receipt = preview.get('backupReceiptSha256') if isinstance(preview, dict) else None
    expected_package = {
        'state': 'RC29_PAIR_VERIFIED', 'candidateImage': RC31_BASELINE_IMAGE,
        'fallbackImage': RC29_BASELINE_IMAGE, 'candidateCommit': RC29_PIN['commit'],
        'candidateLayers': 21, 'sdkVersion': '0.3.3',
        'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'fallbackSdkVersion': '0.3.3',
        'fallbackSdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'candidateVersion': '0.1.10', 'fallbackVersion': '0.1.10',
        'skillSha256': '2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293',
        'fallbackSkillSha256': '2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293',
        'progressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'progressionSha256': 'e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d',
        'progressionPublicPayloadPreserved': True, 'progressionFallbackPayloadPreserved': True,
        'unrelatedSkillPayloadsPreserved': True, 'expectedSkillInventoryUnchanged': True,
        'gatewayStarted': False, 'activationAuthorized': False}
    expected_restore = {
        'state': 'DUAL_TENANT_RC29_RESTORE_PASS', 'candidateImage': RC31_BASELINE_IMAGE,
        'fallbackImage': RC29_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
        'tenantCount': 2, 'candidateVersion': '0.1.10', 'fallbackVersion': '0.1.10',
        'candidateProgressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'eventStatePreserved': True, 'progressionStatePreserved': True, 'gatewayStarted': False, 'schedulerStarted': False}
    restore = prepared.get('restoreStartupRehearsal')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or not isinstance(package, dict) or package != expected_package
            or not isinstance(restore, dict) or restore != expected_restore
            or any(type(package[key]) is not type(value) for key, value in expected_package.items())
            or any(type(restore[key]) is not type(value) for key, value in expected_restore.items())):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC31_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC29_PIN['commit'],
                                    'archiveSha256': RC29_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC31_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC29_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC29_PIN['commit'], 'baseImage': RC31_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC31_BASELINE_IMAGE, pilotGeneration=RC31_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


# RC32 exact correction candidate. Separate enrollment and activation gates.
RC32_BASELINE_IMAGE = 'sha256:1d2d5710579f85e51c14db1765731e1d6e0bc383862506331ec5507558a02d05'
RC32_PIN = {'commit': '160c112c66f92a86803da0819d8d2bc590bb8ea4',
            'archiveSha256': 'fa09021420f65d0210ccfb5e99dd4689cd26ff1330ab9af7869a12a038da60f0',
            'ciRun': '49110860052'}
RC32_GENERATION = {'id': 'active-pilot-rc32-v30', 'baselineCommit': RC31_PIN['commit'],
                   'baselineImage': RC32_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC31_GENERATION['id']}
RC32_PREDECESSOR_ACTIVATION_RUN = '49101762921'
RC32_SOURCE_PATHS = ('CHANGELOG.md', 'VERSION', 'cogs/event_editor.py', 'cogs/event_manager.py',
                     'docs/development/EVENT_EXPERIENCE_PATCH_503.md',
                     'docs/development/GAMERHQ_PRODUCT_ROADMAP.md',
                     'hosts/gamerhq/skill_resources.py', 'hosts/gamerhq/skill_runtime.py',
                     'hosts/gamerhq/web_platform.py', 'tests/fixtures/skill-event-compact-ui.json',
                     'tests/test_event_applications_host.py', 'tests/test_event_skill_discord.py',
                     'tests/test_event_skill_end_to_end.py', 'tests/test_skill_managed_resources.py')
RC32_PROTECTED_SOURCE_PATHS = RC26_PROTECTED_SOURCE_PATHS + ('services',)


def verify_rc32_source_delta(git):
    """Allow only the reviewed bounded RC31-to-RC32 event-scoped temporary voice Host delta."""
    baseline, candidate = RC31_PIN['commit'], RC32_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC32_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC32_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')


def is_rc32_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC32_GENERATION


def rc32_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC31 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC31_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC31_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC32_BASELINE_IMAGE
            or profile.get('baseImage') != RC31_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC29_PIN['commit']
            or prepared.get('candidateCommit') != RC31_PIN['commit']
            or prepared.get('candidateImage') != RC32_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC31_BASELINE_IMAGE
            or prepared.get('generation') != RC31_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC31_GENERATION['id'], 'baselineImage': RC31_BASELINE_IMAGE,
                'candidateImage': RC32_BASELINE_IMAGE, 'fallbackImage': RC31_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC32_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Root-side checks use only immutable primitive values, not application imports.
    package = prepared.get('packageQualification')
    preview = prepared.get('preview')
    receipt = preview.get('backupReceiptSha256') if isinstance(preview, dict) else None
    expected_package = {
        'state': 'RC31_PAIR_VERIFIED', 'candidateImage': RC32_BASELINE_IMAGE,
        'fallbackImage': RC31_BASELINE_IMAGE, 'candidateCommit': RC31_PIN['commit'],
        'candidateLayers': 21, 'sdkVersion': '0.3.3',
        'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'fallbackSdkVersion': '0.3.3',
        'fallbackSdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'candidateVersion': '0.1.10', 'fallbackVersion': '0.1.10',
        'skillSha256': '2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293',
        'fallbackSkillSha256': '2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293',
        'progressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'progressionSha256': 'e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d',
        'progressionPublicPayloadPreserved': True, 'progressionFallbackPayloadPreserved': True,
        'unrelatedSkillPayloadsPreserved': True, 'expectedSkillInventoryUnchanged': True,
        'gatewayStarted': False, 'activationAuthorized': False}
    expected_restore = {
        'state': 'DUAL_TENANT_RC31_RESTORE_PASS', 'candidateImage': RC32_BASELINE_IMAGE,
        'fallbackImage': RC31_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
        'tenantCount': 2, 'candidateVersion': '0.1.10', 'fallbackVersion': '0.1.10',
        'candidateProgressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'eventStatePreserved': True, 'progressionStatePreserved': True, 'gatewayStarted': False, 'schedulerStarted': False}
    restore = prepared.get('restoreStartupRehearsal')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or not isinstance(package, dict) or package != expected_package
            or not isinstance(restore, dict) or restore != expected_restore
            or any(type(package[key]) is not type(value) for key, value in expected_package.items())
            or any(type(restore[key]) is not type(value) for key, value in expected_restore.items())):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC32_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC31_PIN['commit'],
                                    'archiveSha256': RC31_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC32_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC31_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC31_PIN['commit'], 'baseImage': RC32_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC32_BASELINE_IMAGE, pilotGeneration=RC32_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state


# RC33 exact correction candidate. Separate enrollment and activation gates.
RC33_BASELINE_IMAGE = 'sha256:08a95a4d8616aba58c8020acc6fc598b1fa7188f9d3264a6b04f7f19b1af34b7'
RC33_PIN = {'commit': 'de5ad4f6be004494e6b20d4da11b18260c8c9613',
            'archiveSha256': 'd1d9943352d6fb0a0715e1fdcafa3e8e2a5c9e7ac97d9f646febd7ed1921b0bb',
            'ciRun': '49143579401'}
RC33_GENERATION = {'id': 'active-pilot-rc33-v31', 'baselineCommit': RC32_PIN['commit'],
                   'baselineImage': RC33_BASELINE_IMAGE, 'baselineAdmission': 'PILOT_ACTIVE',
                   'previousGeneration': RC32_GENERATION['id']}
RC33_PREDECESSOR_ACTIVATION_RUN = '49122543311'
RC33_SOURCE_PATHS = (
    'CHANGELOG.md',
    'VERSION',
    'cogs/event_manager.py',
    'cogs/game_selector.py',
    'cogs/managed_messages.py',
    'cogs/profile.py',
    'cogs/report_views.py',
    'cogs/server.py',
    'cogs/voice_controls.py',
    'docs/PERMISSIONS.md',
    'docs/development/GAMERHQ_PRODUCT_ROADMAP.md',
    'hosts/gamerhq/event_voice_observations.py',
    'hosts/gamerhq/management_actor_authority.py',
    'hosts/gamerhq/skill_resources.py',
    'hosts/gamerhq/skill_runtime.py',
    'hosts/gamerhq/web_platform.py',
    'services/community_structure_service.py',
    'services/member_profile_service.py',
    'tests/test_event_skill_discord.py',
    'tests/test_event_skill_end_to_end.py',
    'tests/test_event_voice_observations.py',
    'tests/test_game_catalog_import.py',
    'tests/test_game_channels_v2.py',
    'tests/test_game_range_navigation.py',
    'tests/test_managed_messages.py',
    'tests/test_member_profile.py',
    'tests/test_onboarding.py',
    'tests/test_profile_privacy.py',
    'tests/test_server_operations.py',
    'tests/test_skill_managed_resources.py',
    'tests/test_voice_area.py',
    'tests/test_web_platform_service.py',
)
RC33_PROTECTED_SOURCE_PATHS = RC26_PROTECTED_SOURCE_PATHS


def verify_rc33_source_delta(git):
    """Allow only the reviewed bounded RC32-to-RC33 Voice and Member UX Host delta."""
    baseline, candidate = RC32_PIN['commit'], RC33_PIN['commit']
    if (git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines() != list(RC33_SOURCE_PATHS)
            or git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--')):
        raise Denied('MIGRATION_REQUIRES_OWNER')
    for path in RC33_PROTECTED_SOURCE_PATHS:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')


def is_rc33_upgrade(policy):
    return policy.get('tenantPilotGeneration') == RC33_GENERATION


def rc33_upgrade_documents(policy, profile, state, journal, *, source, preparation_digest, cutover_digest):
    """Construct documents from the terminal RC32 transaction; never authorize activation.

    The protected installer must independently verify the old journal bytes,
    actual container identity, effective admission, live health and storage
    before committing these documents under the existing operation lock.
    """
    validate_generation(policy)
    effective_profile(profile, policy)
    prepared = state.get('tenantPilotActivationPrepared')
    if (policy.get('tenantPilotGeneration') != RC32_GENERATION
            or not isinstance(prepared, dict) or not isinstance(journal, dict)
            or state.get('pilotGeneration') != RC32_GENERATION['id']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False
            or state.get('approvedImage') != RC33_BASELINE_IMAGE
            or profile.get('baseImage') != RC32_BASELINE_IMAGE
            or profile.get('applicationHostCommit') != RC31_PIN['commit']
            or prepared.get('candidateCommit') != RC32_PIN['commit']
            or prepared.get('candidateImage') != RC33_BASELINE_IMAGE
            or prepared.get('fallbackImage') != RC32_BASELINE_IMAGE
            or prepared.get('generation') != RC32_GENERATION['id']
            or prepared.get('state') != 'PILOT_ACTIVATION_PREPARED'
            or prepared.get('activationAuthorized') is not False
            or prepared.get('gatewayStarted') is not False
            or prepared.get('containerRollbackRehearsal') != 'PASS'
            or prepared.get('fallbackRollbackRehearsal') != 'PASS'
            or journal.get('phase') != 'PILOT_ACTIVE'
            or journal.get('candidateMayHaveStarted') is not True
            or not isinstance(journal.get('checkpoint'), dict)
            or journal.get('binding') != {
                'generation': RC32_GENERATION['id'], 'baselineImage': RC32_BASELINE_IMAGE,
                'candidateImage': RC33_BASELINE_IMAGE, 'fallbackImage': RC32_BASELINE_IMAGE,
                'preparedSha256': hashlib.sha256(json.dumps(prepared, sort_keys=True,
                                                    separators=(',', ':')).encode()).hexdigest()}
            or not re.fullmatch(r'[0-9a-f]{64}', str(journal.get('baselineContainer', '')))
            or journal.get('activationRun') != RC33_PREDECESSOR_ACTIVATION_RUN
            or not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value)
                       for value, size in ((source, 40), (preparation_digest, 64), (cutover_digest, 64)))):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    # Root-side checks use only immutable primitive values, not application imports.
    package = prepared.get('packageQualification')
    preview = prepared.get('preview')
    receipt = preview.get('backupReceiptSha256') if isinstance(preview, dict) else None
    expected_package = {
        'state': 'RC32_PAIR_VERIFIED', 'candidateImage': RC33_BASELINE_IMAGE,
        'fallbackImage': RC32_BASELINE_IMAGE, 'candidateCommit': RC32_PIN['commit'],
        'candidateLayers': 21, 'sdkVersion': '0.3.3',
        'sdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'fallbackSdkVersion': '0.3.3',
        'fallbackSdkSha256': '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57',
        'candidateVersion': '0.1.11', 'fallbackVersion': '0.1.10',
        'skillSha256': '66a11b0d338c9d9f15b3484ac13018ff8848993a27f8de05aa17ed76958641e3',
        'fallbackSkillSha256': '2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293',
        'progressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'progressionSha256': 'e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d',
        'progressionPublicPayloadPreserved': True, 'progressionFallbackPayloadPreserved': True,
        'unrelatedSkillPayloadsPreserved': True, 'expectedSkillInventoryDeltaVerified': True,
        'gatewayStarted': False, 'activationAuthorized': False}
    expected_restore = {
        'state': 'DUAL_TENANT_RC32_RESTORE_PASS', 'candidateImage': RC33_BASELINE_IMAGE,
        'fallbackImage': RC32_BASELINE_IMAGE, 'backupReceiptSha256': receipt,
        'tenantCount': 2, 'candidateVersion': '0.1.11', 'fallbackVersion': '0.1.10',
        'candidateProgressionVersion': '0.3.0', 'fallbackProgressionVersion': '0.3.0',
        'eventStatePreserved': True, 'progressionStatePreserved': True, 'gatewayStarted': False, 'schedulerStarted': False}
    restore = prepared.get('restoreStartupRehearsal')
    if (not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
            or not isinstance(package, dict) or package != expected_package
            or not isinstance(restore, dict) or restore != expected_restore
            or any(type(package[key]) is not type(value) for key, value in expected_package.items())
            or any(type(restore[key]) is not type(value) for key, value in expected_restore.items())):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    new_policy = {**policy, 'controllerCommit': source, 'tenantPilotGeneration': RC33_GENERATION,
                  'hostPromotion': {**policy['hostPromotion'], 'commit': RC32_PIN['commit'],
                                    'archiveSha256': RC32_PIN['archiveSha256']},
                  'tenantPilotActivation': {**RC33_PIN, 'workflowSha256': preparation_digest},
                  'tenantPilotCutover': {'workflowSha256': cutover_digest, 'fallback': dict(RC32_PIN)}}
    new_profile = {**profile, 'applicationHostCommit': RC32_PIN['commit'], 'baseImage': RC33_BASELINE_IMAGE}
    new_state = {key: value for key, value in state.items()
                 if key not in {'tenantPilotPreview', 'tenantPilotActivationPrepared', 'challenge'}}
    new_state.update(approvedImage=RC33_BASELINE_IMAGE, pilotGeneration=RC33_GENERATION['id'])
    validate_generation(new_policy)
    return new_policy, new_profile, new_state
