from django.db import models


class ReferralReward(models.Model):
    """One free month given to a school because a school it referred started paying."""
    referrer = models.ForeignKey("tenants.School", on_delete=models.CASCADE, related_name="referral_rewards")
    referred = models.OneToOneField("tenants.School", on_delete=models.CASCADE, related_name="rewarded_referral")
    months = models.PositiveSmallIntegerField(default=1)
    granted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-granted_at"]


class DemoLogin(models.Model):
    """The sign-in accounts made for a demo school, so the owner can show each role."""
    school = models.ForeignKey("tenants.School", on_delete=models.CASCADE, related_name="demo_logins")
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="+")
    role_label = models.CharField(max_length=60)
    sort = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort"]
