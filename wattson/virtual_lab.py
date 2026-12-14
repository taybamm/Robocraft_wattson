"""Inventory of virtual PCs. No physical device is accessed or controlled."""
import random
from dataclasses import dataclass
from wattson import config, sim_config as sc
@dataclass(frozen=True)
class VirtualPC:
    pc_id:str
    lab_id:str
    number:int
    is_instructor_pc:bool
    is_protected:bool
    wol_verified:bool
    power_factor:float
    role:str="Student"
    is_admin_pc:bool=False

def build_virtual_labs(seed:int=sc.SIM_SEED)->dict[str,list[VirtualPC]]:
    labs={}
    for lab_id,inventory in config.LABS.items():
        rng=random.Random(f"{seed}-inventory-{lab_id}")
        pcs=[]
        for number in range(1,inventory["student_pcs"]+1):
            protected=number<=sc.PROTECTED_STUDENT_PCS_PER_LAB
            pcs.append(VirtualPC(pc_id=f"{lab_id}-{number:02d}",lab_id=lab_id,number=number,is_instructor_pc=False,is_protected=protected,wol_verified=rng.random()<sc.WOL_VERIFIED_SHARE,power_factor=round(rng.uniform(.9,1.1),4),role="Student",is_admin_pc=False))
        for number in range(1,inventory["admin_pcs"]+1):
            pcs.append(VirtualPC(pc_id=f"{lab_id}-ADMIN",lab_id=lab_id,number=number,is_instructor_pc=True,is_protected=True,wol_verified=False,power_factor=round(rng.uniform(.9,1.1),4),role="Admin",is_admin_pc=True))
        labs[lab_id]=pcs
    return labs
