package com.artifex.domain.fields;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.http.HttpStatus;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.Instant;
import java.util.List;

@RestController
@Validated
@RequestMapping("/api/v1/fields")
public class OccupationFieldController {

    private final OccupationFieldMapper fieldMapper;

    public OccupationFieldController(OccupationFieldMapper fieldMapper) {
        this.fieldMapper = fieldMapper;
    }

    public record OccupationFieldDto(
            String code,
            String displayName,
            String description,
            String status,
            Instant createdAt,
            Instant updatedAt
    ) {
        static OccupationFieldDto from(OccupationFieldEntity entity) {
            return new OccupationFieldDto(
                    entity.getCode(),
                    entity.getDisplayName(),
                    entity.getDescription(),
                    entity.getStatus(),
                    entity.getCreatedAt() == null ? null : entity.getCreatedAt().toInstant(),
                    entity.getUpdatedAt() == null ? null : entity.getUpdatedAt().toInstant()
            );
        }
    }

    @GetMapping
    public ApiEnvelope<PageResult<OccupationFieldDto>> listFields(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String status
    ) {
        LambdaQueryWrapper<OccupationFieldEntity> wrapper = new LambdaQueryWrapper<>();
        if (status != null && !status.isBlank()) {
            wrapper.eq(OccupationFieldEntity::getStatus, status);
        }
        wrapper.orderByAsc(OccupationFieldEntity::getCode);
        Page<OccupationFieldEntity> paged = fieldMapper.selectPage(new Page<>(page, pageSize), wrapper);
        List<OccupationFieldDto> items = paged.getRecords().stream().map(OccupationFieldDto::from).toList();
        return ApiEnvelope.ok(PageResult.of(items, page, pageSize, paged.getTotal()));
    }

    @GetMapping("/{code}")
    public ApiEnvelope<OccupationFieldDto> getField(@PathVariable String code) {
        LambdaQueryWrapper<OccupationFieldEntity> wrapper = new LambdaQueryWrapper<OccupationFieldEntity>()
                .eq(OccupationFieldEntity::getCode, code);
        OccupationFieldEntity entity = fieldMapper.selectOne(wrapper);
        if (entity == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "FIELD_NOT_FOUND", "领域不存在");
        }
        return ApiEnvelope.ok(OccupationFieldDto.from(entity));
    }
}
