import asyncio

from fastapi.testclient import TestClient

from app import main
from app.config import Settings
from app.models import (
    AddressEvaluationRequest,
    Agent1DeliveryStatus,
    BusinessCandidate,
    BusinessLeadSource,
    BusinessSearchRequest,
    Decision,
    DecisionLayerResult,
    FinancialEstimate,
    FinderLead,
    FinderSolarSummary,
    GeocodeDataSource,
    GeocodeResult,
    InstallationTimeline,
    LeadScores,
    NextAction,
    OwnerStatus,
    ResourceLevel,
    RoofSuitability,
    SolarDataSource,
    SolarPotential,
    VisionAnalysis,
)
from app.services.decision import DecisionService
from app.services.finder import BusinessFinderService


def test_finder_skips_failed_candidate_and_finishes() -> None:
    class FakePlacesService:
        async def find_businesses(self, city, categories, max_results):
            return [
                BusinessCandidate(
                    placeId="bad-place",
                    businessName="Broken Lead",
                    category="Logistik",
                    address=f"Broken Lead, {city}, Germany",
                    source=BusinessLeadSource.MOCK,
                ),
                BusinessCandidate(
                    placeId="good-place",
                    businessName="Good Lead",
                    category="Autohaus",
                    address=f"Good Lead, {city}, Germany",
                    source=BusinessLeadSource.MOCK,
                ),
            ]

    service = BusinessFinderService(
        settings=Settings(
            finder_max_places_per_run=2,
            finder_candidate_concurrency=2,
            finder_candidate_timeout_seconds=1,
        ),
        places_service=FakePlacesService(),
    )

    async def fake_process_candidate(candidate, trace, trace_callback, index, total):
        if candidate.placeId == "bad-place":
            raise RuntimeError("upstream exploded")
        return FinderLead(
            leadId="FINDER-GOOD",
            source=BusinessLeadSource.MOCK,
            businessName=candidate.businessName,
            category=candidate.category,
            address=candidate.address,
            solar=FinderSolarSummary(
                estimatedKwPeak=10,
                yearlyEnergyKwh=9500,
                panelCount=25,
                profitabilityScore=0.72,
                decision=Decision.PURSUE,
            ),
            vision=VisionAnalysis(
                visualSolarPotentialScore=0.8,
                roofType="flat_commercial_roof",
                blockers=[],
                confidence=0.85,
            ),
            qualified=True,
            qualificationReason="Qualified by Agent 2 and Featherless vision",
            sentToAgent1=False,
            agent1Status=Agent1DeliveryStatus.SKIPPED,
            agent1Warning="test skip",
        )

    service._process_candidate = fake_process_candidate

    result = asyncio.run(service.run(BusinessSearchRequest(city="Frankfurt am Main")))

    assert result.discoveredCount == 2
    assert result.qualifiedCount == 1
    assert [lead.businessName for lead in result.leads] == ["Good Lead"]
    assert any(event.status == "ERROR" for event in result.trace)
    assert result.trace[-1].step == "Finder abgeschlossen"


def test_gemini_cannot_override_renter_reject_gate(monkeypatch) -> None:
    service = DecisionService(Settings(gemini_api_key="fake-key"))

    async def fake_gemini_decision(**kwargs):
        return DecisionLayerResult(
            decision=Decision.PURSUE,
            resourceLevel=ResourceLevel.HIGH_TOUCH,
            nextAction=NextAction.GENERATE_OFFER_AND_SCHEDULE_CONSULTATION,
            assignedRep=kwargs["assigned_rep"],
            reasoning="LLM wanted to pursue this lead.",
        )

    monkeypatch.setattr(service, "_try_gemini_decision", fake_gemini_decision)

    result = asyncio.run(
        service.decide(
            request=AddressEvaluationRequest(
                address="Teststrasse 1, Frankfurt",
                ownerStatus=OwnerStatus.RENTER,
                installationTimeline=InstallationTimeline.WITHIN_1_MONTH,
                budgetRange="30000-40000",
            ),
            geocode=GeocodeResult(
                inputAddress="Teststrasse 1",
                formattedAddress="Teststrasse 1",
                latitude=50.1,
                longitude=8.6,
                dataSource=GeocodeDataSource.MOCK,
            ),
            solar=SolarPotential(
                maxPanels=32,
                panelCapacityWatts=410,
                maxSunshineHoursPerYear=1050,
                estimatedKwPeak=13.1,
                yearlyEnergyKwh=12500,
                roofOrientationScore=0.9,
                roofPitchScore=0.8,
                roofSuitability=RoofSuitability.GOOD,
                dataSource=SolarDataSource.MOCK,
            ),
            financials=FinancialEstimate(
                estimatedPriceMin=21000,
                estimatedPriceMax=27000,
                annualSavingsEstimate=2700,
                paybackYears=8.9,
            ),
            scores=LeadScores(
                leadFitScore=0.88,
                profitabilityScore=0.86,
                ghostingRiskScore=0.18,
            ),
            lead_id="L-RENTER",
        )
    )

    assert result.decision == Decision.REJECT
    assert result.nextAction == NextAction.CLOSE_OUT_NOT_A_FIT


def test_finder_stream_rejects_blank_city() -> None:
    client = TestClient(main.app)

    response = client.get("/finder/stream?city=%20")

    assert response.status_code == 422
