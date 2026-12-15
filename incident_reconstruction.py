"""Sourced incident chronology; no invented third-act outcome or map precision."""
def build(lead,ledger):
    claims=[ledger['claims'][cid] for cid in lead['incident_claim_ids'] if cid in ledger['claims']]
    if len(claims)!=len(lead['incident_claim_ids']):raise ValueError('INCIDENT_CLAIM_MISMATCH')
    uncertainty=[]
    if not lead.get('incident_time_verified'):uncertainty.append('TIME UNVERIFIED')
    if not lead.get('location_verified'):uncertainty.append('LOCATION APPROXIMATE')
    return {'editorial_format':'incident_reconstruction','dossier_id':lead['dossier_id'],
            'acts':[{'act':1,'label':'What the linked source reports','claim_ids':lead['incident_claim_ids']},
                    {'act':2,'label':'Known timeline and context','claim_ids':lead['incident_claim_ids'],
                     'map_mode':'coordinate_free_schematic' if not lead.get('location_verified') else 'verified_location_label'},
                    {'act':3,'label':'Investigation or case status pending/unknown','claim_ids':[],
                     'outcome':'PENDING_OR_UNKNOWN','not_a_conviction':True}],
            'media_use':lead['allowed_use'],'neutral_graphic_required':lead['allowed_use']=='LINK_ONLY',
            'uncertainty_labels':uncertainty,'source_refs':lead['evidence_refs'],
            'original_channel_strategy_unchanged':True}
