from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import APP_ROOT
from app.modules.claim.exceptions import (
    ApplicationFormNotFoundError,
    ClaimNotFoundError,
)
from app.modules.claim.models import Claim
from app.modules.claim.repository import ClaimRepository
from app.modules.claim.schemas import (
    ClaimGuideMaterial,
    ClaimGuideResponse,
    ClaimGuideStep,
)
from app.modules.policy.service import PolicyService

APPLICATION_FORM_PATH = APP_ROOT / "data" / "claim-application-form.pdf"

COMMON_STEPS: list[ClaimGuideStep] = [
    ClaimGuideStep(
        title="1. 及时报案",
        description="出险后尽快通过保险公司官方客服热线、App 或公众号报案，说明出险时间、地点与经过。",
    ),
    ClaimGuideStep(
        title="2. 准备理赔材料",
        description="按材料清单收集身份证明、保单号、医疗/事故证明及理赔申请表，确保复印件清晰完整。",
    ),
    ClaimGuideStep(
        title="3. 提交理赔申请",
        description="线上上传电子材料或按指引寄送纸质原件至保险公司理赔审核部门。",
    ),
    ClaimGuideStep(
        title="4. 审核与赔付",
        description="保险公司审核通过后，理赔款将直接打入被保人或受益人指定的银行账户。",
    ),
]

CATEGORY_MATERIALS: dict[str, list[ClaimGuideMaterial]] = {
    "medical": [
        ClaimGuideMaterial(name="理赔申请表", required=True, remark="下载填写并由申请人签字"),
        ClaimGuideMaterial(name="被保人身份证明及银行卡", required=True, remark="身份证正反面与收款借记卡"),
        ClaimGuideMaterial(name="门急诊病历/出院小结", required=True, remark="需加盖医院公章"),
        ClaimGuideMaterial(name="医疗费用发票及费用明细清单", required=True, remark="含医保结算单（如有社保报销）"),
    ],
    "critical_illness": [
        ClaimGuideMaterial(name="理赔申请表", required=True, remark="下载填写并由申请人签字"),
        ClaimGuideMaterial(name="被保人身份证明及银行卡", required=True, remark="身份证正反面与收款借记卡"),
        ClaimGuideMaterial(name="二级及以上公立医院诊断证明书", required=True, remark="须明确写明确诊疾病名称"),
        ClaimGuideMaterial(name="病理/影像/实验室检查报告", required=True, remark="作为确诊重疾的核心医学依据"),
    ],
    "accident": [
        ClaimGuideMaterial(name="理赔申请表", required=True, remark="下载填写并由申请人签字"),
        ClaimGuideMaterial(name="被保人身份证明及银行卡", required=True, remark="身份证正反面与收款借记卡"),
        ClaimGuideMaterial(name="意外事故证明", required=True, remark="如交通事故认定书、报警回执或单位事故说明"),
        ClaimGuideMaterial(name="门急诊病历与医疗费用发票", required=False, remark="申请意外医疗报销时必需"),
    ],
    "life": [
        ClaimGuideMaterial(name="理赔申请表", required=True, remark="由受益人填写并签字"),
        ClaimGuideMaterial(name="受益人身份证明及关系证明", required=True, remark="户口本、结婚证或出生医学证明"),
        ClaimGuideMaterial(name="医学死亡证明或伤残鉴定报告", required=True, remark="由公安/医院或具备资质的鉴定机构出具"),
    ],
}

COMMON_NOTES: list[str] = [
    "请在保险事故发生后尽快报案，避免因延迟报案导致事故性质难以核实。",
    "所有医疗发票原件、医保分割单和检查报告建议提前拍照留底。",
    "具体赔付比例、免赔额及责任免除请以本保单对应保险条款为准。",
]


class ClaimService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = ClaimRepository(session)
        self.policy_service = PolicyService(session)

    async def list_claims(
        self,
        user_id: int,
        policy_id: UUID | None = None,
        status: str | None = None,
    ) -> list[Claim]:
        """10.1 查询当前用户的理赔记录列表"""
        return await self.repository.list_by_user(
            user_id=user_id,
            policy_id=policy_id,
            status=status,
        )

    async def get_claim(
        self,
        user_id: int,
        claim_id: UUID,
    ) -> Claim:
        """10.2 按 ID 查询理赔详情，不存在或非本人时抛出 404"""
        claim = await self.repository.find_owned(claim_id, user_id)
        if claim is None:
            raise ClaimNotFoundError
        return claim

    async def get_claim_guide(
        self,
        user_id: int,
        policy_id: UUID,
    ) -> ClaimGuideResponse:
        """10.4 根据保单 ID 生成对应险种的理赔指引"""
        # 复用 PolicyService：自动校验保单存在且归属当前用户，否则抛出 404 POLICY_NOT_FOUND
        policy = await self.policy_service.get_policy(user_id, policy_id)

        product_name = (
            policy.product.name
            if policy.product
            else str(policy.policy_snapshot.get("product_name", "保险产品"))
        )
        category = (
            policy.product.category
            if policy.product
            else str(policy.policy_snapshot.get("category", "medical"))
        )
        materials = CATEGORY_MATERIALS.get(category, CATEGORY_MATERIALS["medical"])

        return ClaimGuideResponse(
            policy_id=policy.id,
            product_id=policy.product_id,
            product_name=product_name,
            download_uri="/api/v1/claim-guides/application-form",
            steps=COMMON_STEPS,
            materials=materials,
            notes=COMMON_NOTES,
        )

    @staticmethod
    def get_application_form_path() -> Path:
        """10.3 获取理赔申请表 PDF 路径，文件不存在时抛出 404"""
        if not APPLICATION_FORM_PATH.is_file():
            raise ApplicationFormNotFoundError
        return APPLICATION_FORM_PATH